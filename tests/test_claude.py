import contextlib
import io
import json
import os
import pty
import re
import tempfile
import unittest
from pathlib import Path
from unittest import mock

from agyhub import claude_cli
from agyhub.core import claude
from agyhub.core import input as key_input
from agyhub.i18n.translations import TRANSLATIONS
from agyhub.ui import claude_view
from agyhub.ui.claude_header import SCENE_HEIGHT, claude_header
from agyhub.ui.text import fit


def user(text, cwd, **extra):
    return dict({'type': 'user', 'cwd': cwd, 'message': {'role': 'user', 'content': text}}, **extra)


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

    def run_keys(self, *keys, limit=2, resume_code=0):
        with mock.patch.object(claude_view, 'read_key', side_effect=list(keys)), \
             mock.patch.object(claude_view, 'resume_claude_session', return_value=resume_code) as resume, \
             contextlib.redirect_stdout(io.StringIO()):
            claude_view.run_claude_view(limit)
        return [c[0][0]['id'] for c in resume.call_args_list]

    def test_navigation(self):
        down, right = '\x1b[B', '\x1b[C'
        self.assertEqual(self.run_keys('\n'), ['id0'])
        self.assertEqual(self.run_keys(down, down, '\n'), ['id2'])
        self.assertEqual(self.run_keys(right, right, right, '\n'), ['id4'])
        self.assertEqual(self.run_keys('4', '\n'), ['id3'])
        self.assertEqual(self.run_keys('9', '9', '\n', 'q'), [])
        self.assertEqual(self.run_keys('\x1b'), [])

    def test_search_then_resume(self):
        self.assertEqual(self.run_keys('s', *'chat number-3', '\n', '\n'), ['id3'])

    def test_failed_resume_returns_to_list(self):
        self.assertEqual(self.run_keys('\n', 'x', 'q', resume_code=1), ['id0'])

    def test_pin_keeps_cursor_on_session(self):
        self.assertEqual(self.run_keys('3', '\x7f', '\x1b[B', '\x1b[B', 'p', '\n'), ['id2'])
        self.assertEqual(claude.get_claude_sessions()[0]['id'], 'id2')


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


if __name__ == '__main__':
    unittest.main()
