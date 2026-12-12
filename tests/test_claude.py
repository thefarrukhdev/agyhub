import contextlib
import io
import json
import os
import pty
import re
import sqlite3
import subprocess
import sys
import tempfile
import threading
import unittest
from pathlib import Path
from unittest import mock

from agyhub import claude_cli
from agyhub.core import claude
from agyhub.core import input as key_input
from agyhub.core import session as agy_session
from agyhub.core import updater
from agyhub.i18n.translations import TRANSLATIONS
from agyhub.ui import claude_table, claude_view
from agyhub.ui.claude_header import SCENE_HEIGHT, claude_header
from agyhub.ui.claude_preview import preview_lines
from agyhub.ui.text import _char_width, fit, wrap


def user(text, cwd, **extra):
    return dict({'type': 'user', 'cwd': cwd, 'message': {'role': 'user', 'content': text}}, **extra)


def claude_says(*blocks, **extra):
    return dict({'type': 'assistant', 'message': {'role': 'assistant', 'content': list(blocks)}}, **extra)


def text(value):
    return {'type': 'text', 'text': value}


def columns_of(line):
    return sum(map(_char_width, re.sub(r'\x1b\[[0-9;]*m', '', line)))


class ClaudeTestCase(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.base = Path(tmp.name).resolve()
        for patcher in (
            mock.patch.dict(os.environ, {'CLAUDE_CONFIG_DIR': str(self.base / 'claude')}),
            mock.patch.object(claude, 'DB_PATH', self.base / 'cache' / 'claude.db'),
        ):
            patcher.start()
            self.addCleanup(patcher.stop)

    def project(self, name):
        path = self.base / name
        path.mkdir(exist_ok=True)
        return str(path)

    def write(self, session_id, cwd, entries, mtime=1000):
        folder = claude.claude_projects_dir() / claude._project_dir_name(cwd)
        folder.mkdir(parents=True, exist_ok=True)
        path = folder / (session_id + '.jsonl')
        path.write_text('\n'.join(e if isinstance(e, str) else json.dumps(e) for e in entries), encoding='utf-8')
        os.utime(path, (mtime, mtime))
        return path


class ParseTest(ClaudeTestCase):
    def test_uses_start_directory_even_if_session_moved(self):
        start, other = self.project('my.app'), self.project('other')
        path = self.write('a', start, [user('hi', other), user('hi', start), user('hi', other)])
        self.assertEqual(claude.parse_transcript(path)['cwd'], start)

    def test_title_priority(self):
        cwd = self.project('app')
        entries = [user('first prompt', cwd)]
        self.assertEqual(claude.parse_transcript(self.write('a', cwd, entries))['title'], 'first prompt')
        entries += [{'type': 'ai-title', 'aiTitle': 'Old'}, {'type': 'ai-title', 'aiTitle': 'New'}]
        self.assertEqual(claude.parse_transcript(self.write('a', cwd, entries))['title'], 'New')
        entries.insert(0, {'type': 'custom-title', 'customTitle': 'Mine'})
        self.assertEqual(claude.parse_transcript(self.write('a', cwd, entries))['title'], 'Mine')

    def test_only_typed_text_is_kept(self):
        cwd = self.project('app')
        path = self.write('a', cwd, [
            'not json', '[1, 2]', '{"type": "user", "message": null}',
            user('meta', cwd, isMeta=True),
            user('sidechain', cwd, isSidechain=True),
            user('notification', cwd, origin={'kind': 'task-notification'}),
            user([{'type': 'tool_result', 'content': 'tooloutput'}], cwd),
            user('<command-name>/clear</command-name>', cwd),
            user([{'type': 'text', 'text': '<system-reminder>hidden</system-reminder>real [Image #1]'}], cwd),
        ])
        parsed = claude.parse_transcript(path)
        self.assertEqual(parsed['title'], 'real')
        for word in ('meta', 'sidechain', 'notification', 'tooloutput', '/clear', 'hidden'):
            self.assertNotIn(word, parsed['haystack'].replace(cwd.casefold(), ''))

    def test_preview_keeps_the_final_answer_of_each_turn(self):
        cwd = self.project('app')
        path = self.write('a', cwd, [
            user('question', cwd),
            claude_says({'type': 'thinking', 'thinking': 'secret thought'}),
            claude_says(text('let me look')),
            claude_says({'type': 'tool_use', 'name': 'Bash', 'input': {}}),
            claude_says(text('subagent'), isSidechain=True),
            claude_says(text('final \x1b[2Janswer')),
            user('This session is being continued...', cwd, isCompactSummary=True),
            user('thanks', cwd),
            claude_says(text('API Error'), isApiErrorMessage=True),
        ])
        parsed = claude.parse_transcript(path)
        self.assertEqual(json.loads(parsed['preview']), [
            ['user', 'question'], ['claude', 'final answer'], ['user', 'thanks']])
        self.assertEqual(parsed['messages'], 2)
        self.assertNotIn('continued', parsed['haystack'])

    def test_preview_drops_markdown(self):
        reply = '## Done\n\n**Two** `files`, see [docs](https://x.y):\n- one\n- two\n\n| A | B |\n|---|:--|\n| 1 | 2 |\n\n```bash\nls -la | wc\n```'
        self.assertEqual(claude._assistant_text(claude_says(text(reply))),
                         'Done Two files, see docs: • one • two A | B 1 | 2 ls -la | wc')

    def test_preview_is_bounded(self):
        cwd = self.project('app')
        path = self.write('a', cwd, [user('x' * 5000 + str(i), cwd) for i in range(50)])
        preview = json.loads(claude.parse_transcript(path)['preview'])
        self.assertEqual(len(preview), claude._PREVIEW_MESSAGES)
        self.assertEqual(len(preview[0][1]), claude._PREVIEW_CHARS)

    def test_escape_sequences_are_removed(self):
        self.assertEqual(claude.clean_text('a\x1b[2J\x1b]0;title\x07b\n\tc\x00'), 'ab c')


class SessionsTest(ClaudeTestCase):
    def test_lists_all_projects_newest_first_and_skips_empty(self):
        one, two = self.project('one'), self.project('two')
        self.write('a', one, [user('x', one)], mtime=1000)
        self.write('b', two, [user('y', two)], mtime=2000)
        self.write('c', two, [{'type': 'mode'}], mtime=3000)
        self.assertEqual([(s['id'], s['project']) for s in claude.get_claude_sessions()], [('b', 'two'), ('a', 'one')])

    def test_search_covers_messages_tags_and_cyrillic(self):
        cwd = self.project('app')
        self.write('a', cwd, [user('title', cwd), user('Интеллекс SAYTI', cwd)])
        self.write('b', cwd, [user('something else', cwd)])
        claude.set_claude_tag('b', 'Muhim')
        find = lambda q: [s['id'] for s in claude.get_claude_sessions(q)]
        self.assertEqual(find('sayti интеллекс'), ['a'])
        self.assertEqual(find('muhim'), ['b'])
        self.assertEqual(find('sayti muhim'), [])

    def test_search_ignores_home_prefix(self):
        with mock.patch.object(claude.Path, 'home', return_value=self.base):
            cwd = self.project('app')
            self.write('a', cwd, [user('x', cwd)])
            self.assertEqual(claude.get_claude_sessions(self.base.name), [])
            self.assertEqual(len(claude.get_claude_sessions('app')), 1)

    def test_cache_parses_only_changes_and_forgets_deleted(self):
        cwd = self.project('app')
        path = self.write('a', cwd, [user('one', cwd)])
        self.write('empty', cwd, [{'type': 'mode'}])
        with mock.patch.object(claude, 'parse_transcript', wraps=claude.parse_transcript) as parse:
            claude.get_claude_sessions()
            claude.get_claude_sessions()
            self.assertEqual(parse.call_count, 2)
            self.write('a', cwd, [user('changed', cwd)], mtime=2000)
            self.assertEqual(claude.get_claude_sessions()[0]['prompt'], 'changed')
            self.assertEqual(parse.call_count, 3)
        path.unlink()
        self.assertEqual(claude.get_claude_sessions(), [])

    def test_tags_and_pins_survive_parser_upgrade_and_leave_transcripts_alone(self):
        cwd = self.project('app')
        old = self.write('old', cwd, [user('x', cwd)], mtime=1000)
        self.write('new', cwd, [user('y', cwd)], mtime=2000)
        before = old.read_bytes()
        claude.set_claude_pin('old', True)
        claude.set_claude_tag('old', 'keep')
        with mock.patch.object(claude, '_PARSER_VERSION', claude._PARSER_VERSION + 1):
            first = claude.get_claude_sessions()[0]
        self.assertEqual((first['id'], first['pinned'], first['tag']), ('old', True, 'keep'))
        self.assertEqual(old.read_bytes(), before)
        self.assertEqual(os.listdir(str(old.parent)), sorted(['new.jsonl', 'old.jsonl'], key=os.listdir(str(old.parent)).index))

    def test_name_replaces_title_and_both_are_searchable(self):
        cwd = self.project('app')
        self.write('a', cwd, [user('hi', cwd)])
        claude.set_claude_name('a', 'Vercel \x1b[31mdeploy')
        self.assertEqual(claude.get_claude_sessions()[0]['prompt'], 'Vercel deploy')
        self.assertEqual(len(claude.get_claude_sessions('vercel hi')), 1)
        claude.set_claude_name('a', '')
        self.assertEqual(claude.get_claude_sessions()[0]['prompt'], 'hi')

    def test_upgrades_database_of_2_2_0(self):
        cwd = self.project('app')
        self.write('a', cwd, [user('x', cwd)])
        claude.DB_PATH.parent.mkdir(parents=True)
        conn = sqlite3.connect(str(claude.DB_PATH))
        conn.executescript("""
            CREATE TABLE claude_sessions (session_id TEXT PRIMARY KEY, path TEXT NOT NULL, mtime_ns INTEGER NOT NULL,
                size INTEGER NOT NULL, title TEXT NOT NULL, cwd TEXT NOT NULL, branch TEXT NOT NULL, haystack TEXT NOT NULL);
            CREATE TABLE claude_meta (session_id TEXT PRIMARY KEY, tag TEXT NOT NULL DEFAULT '', pinned INTEGER NOT NULL DEFAULT 0);
            INSERT INTO claude_meta VALUES ('a', 'work', 1);
            PRAGMA user_version = 1;
        """)
        conn.close()
        claude.set_claude_name('a', 'named')
        session = claude.get_claude_sessions()[0]
        self.assertEqual((session['prompt'], session['tag'], session['pinned']), ('named', 'work', True))

    def test_live_sessions(self):
        folder = self.base / 'claude' / 'sessions'
        folder.mkdir(parents=True)
        gone = subprocess.Popen([sys.executable, '-c', ''])
        gone.wait()
        started = claude._process_start(os.getpid())
        records = {
            'mine': {'pid': os.getpid(), 'sessionId': 'mine', 'procStart': started},
            'gone': {'pid': gone.pid, 'sessionId': 'gone', 'procStart': '1'},
            'bad-pid': {'pid': 'x', 'sessionId': 'bad'},
            'list': [1],
        }
        if started is not None:  # no /proc on macOS
            records['reused'] = {'pid': os.getpid(), 'sessionId': 'reused', 'procStart': '1'}
        for name, record in records.items():
            (folder / (name + '.json')).write_text(json.dumps(record))
        (folder / 'broken.json').write_text('{')
        self.assertEqual(claude.get_live_session_ids(), {'mine'})

        cwd = self.project('app')
        self.write('mine', cwd, [user('x', cwd)], mtime=2000)
        self.write('other', cwd, [user('y', cwd)], mtime=1000)
        self.assertEqual([s['live'] for s in claude.get_claude_sessions()], [True, False])

    def test_database_is_private(self):
        claude.get_claude_sessions()
        self.assertEqual(claude.DB_PATH.stat().st_mode & 0o777, 0o600)

    def test_resume_runs_in_start_directory(self):
        cwd = self.project('app')
        with mock.patch.object(claude.shutil, 'which', return_value='/bin/claude'), \
             mock.patch.object(claude.subprocess, 'call', return_value=0) as call:
            claude.resume_claude_session({'id': 'abc', 'cwd': cwd})
            call.assert_called_once_with(['/bin/claude', '--resume', 'abc'], cwd=cwd)
            with self.assertRaises(claude.ClaudeLaunchError):
                claude.resume_claude_session({'id': 'abc', 'cwd': cwd + '-gone'})


class ViewTest(ClaudeTestCase):
    def setUp(self):
        super().setUp()
        self.cwd = self.project('app')
        for i in range(5):
            self.write('id{}'.format(i), self.cwd, [user('chat number-{}'.format(i), self.cwd)], mtime=9000 - i)

    def run_keys(self, *keys, limit=2, resume_code=0, live=(), answers=(), newer=None):
        update = updater.UpdateCheck()
        update.version = newer
        self.out = io.StringIO()
        with mock.patch.object(claude_view, 'read_key', side_effect=list(keys)), \
             mock.patch.object(claude_view, 'resume_claude_session', return_value=resume_code) as resume, \
             mock.patch.object(claude_view, 'get_live_session_ids', return_value=set(live)), \
             mock.patch.object(claude_view, 'perform_update') as self.perform_update, \
             mock.patch.object(claude_view.UpdateCheck, 'start', return_value=update), \
             mock.patch('builtins.input', side_effect=list(answers)), \
             contextlib.redirect_stdout(self.out):
            claude_view.run_claude_view(limit)
        return [c[0][0]['id'] for c in resume.call_args_list]

    def test_navigation(self):
        down, right = '\x1b[B', '\x1b[C'
        self.assertEqual(self.run_keys('\n', 'q'), ['id0'])
        self.assertEqual(self.run_keys(down, down, '\n', 'q'), ['id2'])
        self.assertEqual(self.run_keys(right, right, right, '\n', 'q'), ['id4'])
        self.assertEqual(self.run_keys('4', '\n', 'q'), ['id3'])
        self.assertEqual(self.run_keys('9', '9', '\n', 'q'), [])
        self.assertEqual(self.run_keys('\x1b'), [])

    def test_search_then_resume(self):
        self.assertEqual(self.run_keys('s', *'chat number-3', '\n', '\n', 'q'), ['id3'])

    def test_returns_to_the_same_chat_after_resume(self):
        self.assertEqual(self.run_keys('3', '\n', '\n', 'q'), ['id2', 'id2'])

    def test_failed_resume_waits_for_a_key(self):
        self.assertEqual(self.run_keys('\n', 'x', 'q', resume_code=1), ['id0'])

    def test_pin_keeps_cursor_on_session(self):
        self.assertEqual(self.run_keys('3', '\x7f', '\x1b[B', '\x1b[B', 'p', '\n', 'q'), ['id2'])
        self.assertEqual(claude.get_claude_sessions()[0]['id'], 'id2')

    def test_rename(self):
        self.run_keys('\x1b[B', 'r', 'q', answers=['  My name '])
        self.assertEqual(claude.get_claude_sessions()[1]['prompt'], 'My name')

    def test_asks_before_opening_a_live_chat(self):
        self.assertEqual(self.run_keys('\n', 'q', live=['id0'], answers=['']), [])
        self.assertEqual(self.run_keys('\n', 'q', live=['id0'], answers=['y']), ['id0'])
        self.assertEqual(self.run_keys('\n', 'q', live=['id1']), ['id0'])

    def test_normal_screen_is_restored_around_claude_and_on_exit(self):
        def switches():
            return re.findall(r'\x1b\[\?1049([hl])', self.out.getvalue())
        self.run_keys('\n', 'q')
        self.assertEqual(switches(), ['h', 'l', 'h', 'l'])
        with self.assertRaises(KeyboardInterrupt):
            self.run_keys(KeyboardInterrupt)
        self.assertEqual(switches(), ['h', 'l'])

    def test_update_notice(self):
        self.run_keys('u', 'q')
        self.perform_update.assert_not_called()
        self.assertNotIn('[u]', self.out.getvalue())
        self.run_keys('', 'u', 'q', newer='9.9.9')
        self.perform_update.assert_called_once_with()
        self.assertIn('9.9.9', self.out.getvalue())


class LayoutTest(ClaudeTestCase):
    def session(self, **changes):
        return dict({
            'id': 'a', 'prompt': 'Chat 日本語 ' * 20, 'cwd': '/srv/' + 'long' * 40, 'project': 'p' * 60, 'branch': 'main',
            'relative': 'now', 'tag': '', 'pinned': False, 'live': True, 'messages': 3,
            'preview': [['user', 'savol ' * 60], ['claude', 'https://' + 'x' * 900], ['user', '日本語 ' * 90]],
        }, **changes)

    def test_fits_every_terminal_size(self):
        for columns, rows in ((60, 15), (80, 24), (127, 30), (128, 30), (187, 46), (300, 80)):
            size = os.terminal_size((columns, rows))
            with mock.patch('shutil.get_terminal_size', return_value=size):
                count = min(15, claude_table.rows_that_fit())
                for sessions in ([], [self.session()], [self.session()] * count):
                    out = io.StringIO()
                    with contextlib.redirect_stdout(out):
                        claude_table.print_claude_table(sessions, len(sessions), 0, 1, 1, selected_idx=0, notice='n' * 400)
                    lines = out.getvalue().split('\n')
                    # Two more lines follow: key help and the prompt
                    self.assertLessEqual(len(lines) - 1 + 2, rows, (columns, rows, len(sessions)))
                    table = lines[next(i for i, line in enumerate(lines) if '┼' in line):]
                    for line in table:
                        self.assertLessEqual(columns_of(line), columns, (columns, rows, line))

    def test_preview_only_on_wide_terminals(self):
        for columns, shown in ((100, False), (187, True)):
            out = io.StringIO()
            with mock.patch('shutil.get_terminal_size', return_value=os.terminal_size((columns, 46))), \
                 contextlib.redirect_stdout(out):
                claude_table.print_claude_table([self.session()], 1, 0, 1, 1, selected_idx=0)
            self.assertEqual('https://xxx' in out.getvalue(), shown)

    def test_preview_block_is_exact(self):
        for height in range(1, 30):
            lines = preview_lines(self.session(), 50, height)
            self.assertEqual(len(lines), height)
            self.assertEqual({columns_of(line) for line in lines}, {50})

    def test_wrap(self):
        self.assertEqual(wrap('aa bb cc', 5, 9), ['aa bb', 'cc'])
        self.assertEqual(wrap('aa bb cc', 5, 1), ['aa b…'])
        self.assertEqual(wrap('aa bbbbb', 5, 1), ['aa…'])
        self.assertEqual(wrap('abcdefg', 3, 9), ['abc', 'def', 'g'])
        self.assertEqual(wrap('abcdefg', 3, 2), ['abc', 'de…'])
        self.assertEqual(wrap('', 3, 2), [])


class UpdaterTest(unittest.TestCase):
    def check(self, body):
        with mock.patch.object(updater, 'VERSION', '2.10.0'), \
             mock.patch.object(updater.urllib.request, 'urlopen', side_effect=lambda *a, **k: io.BytesIO(body)):
            return updater.fetch_newer_version()

    def test_only_newer_versions_count(self):
        self.assertEqual(self.check(b'VERSION = "2.11.0"\n'), '2.11.0')
        self.assertIsNone(self.check(b'VERSION = "2.10.0"\n'))
        self.assertIsNone(self.check(b'VERSION = "2.9.9"\n'))
        self.assertIsNone(self.check(b'404: Not Found'))

    def test_offline_is_silent(self):
        with mock.patch.object(updater.urllib.request, 'urlopen', side_effect=OSError):
            self.assertIsNone(updater.fetch_newer_version())


class CliTest(ClaudeTestCase):
    def run_cli(self, *argv):
        out = io.StringIO()
        with mock.patch('sys.argv', ['claudehub'] + list(argv)), \
             contextlib.redirect_stdout(out), contextlib.redirect_stderr(out):
            with self.assertRaises(SystemExit) as ctx:
                claude_cli.main()
        return ctx.exception.code, out.getvalue()

    def test_list_tag_pin_and_unknown(self):
        cwd = self.project('app')
        self.write('abcdef12', cwd, [user('my chat', cwd)])
        self.assertEqual(self.run_cli('1', '-t', 'work', '--pin')[0], 0)
        code, out = self.run_cli('--list')
        self.assertEqual(code, 0)
        self.assertIn('* [work] my chat', out)
        self.assertEqual(self.run_cli('abcd', '--name', 'renamed')[0], 0)
        self.assertIn('* [work] renamed', self.run_cli('--list')[1])
        self.assertEqual(self.run_cli('nope')[0], 1)
        self.assertEqual(self.run_cli('--pin')[0], 2)


class MiscTest(unittest.TestCase):
    def test_fit_counts_terminal_columns(self):
        self.assertEqual(fit('abc', 5), 'abc  ')
        self.assertEqual(fit('abcdef', 4), 'abc…')
        self.assertEqual(fit('日本語', 4), '日… ')

    def test_header_never_wraps(self):
        for columns in (20, 75, 76, 80, 120, 250):
            for scene in (True, False):
                lines = claude_header('Title ' * 60, 'stats', columns, with_scene=scene)
                self.assertEqual(len(lines), SCENE_HEIGHT if scene and columns >= 76 else 3)
                for line in lines:
                    column = 0
                    for token in re.findall(r'\x1b\[\d+C|\x1b\[[0-9;]*m|.|\r', line):
                        if token == '\r':
                            column = 0
                        elif token.endswith('C') and token[0] == '\x1b':
                            column += int(token[2:-1])
                        elif token[0] != '\x1b':
                            column += 1
                            self.assertLess(column, max(columns, 16))

    def test_translations_complete(self):
        for lang in ('ru', 'uz'):
            self.assertEqual(set(TRANSLATIONS['en']), set(TRANSLATIONS[lang]))

    def test_read_key(self):
        master, slave = pty.openpty()
        self.addCleanup(os.close, master)
        with os.fdopen(slave, 'r') as tty_in, mock.patch('sys.stdin', tty_in):
            for key in ('a', 'я', '\x1b[A', '\x1b'):
                os.write(master, key.encode())
                self.assertEqual(key_input.read_key(), key)
            wake = threading.Event()
            os.write(master, b'b')
            self.assertEqual(key_input.read_key(wake), 'b')
            wake.set()
            self.assertEqual(key_input.read_key(wake), '')

    def test_one_hour_is_singular(self):
        now = agy_session.datetime.now().timestamp()
        with mock.patch('agyhub.i18n.manager.CURRENT_LANG', 'en'):
            self.assertEqual(agy_session.get_relative_time(now - 3700), '1 hr ago')
            self.assertEqual(agy_session.get_relative_time(now - 7300), '2 hrs ago')


if __name__ == '__main__':
    unittest.main()
