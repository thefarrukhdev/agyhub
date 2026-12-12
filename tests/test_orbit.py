import contextlib
import io
import json
import os
import re
import tempfile
import unittest
from pathlib import Path
from unittest import mock

from agyhub import cli
from agyhub.core import session as agy_session
from agyhub.ui import orbit_table
from agyhub.ui.accounts_table import print_accounts_table
from agyhub.ui.canvas import Canvas
from agyhub.ui.orbit_header import LOGO_HEIGHT, SCENE_HEIGHT, orbit_header
from agyhub.ui.rules_table import print_rules_table
from agyhub.ui.table import print_beautiful_table
from agyhub.ui.text import _char_width

SIZES = ((60, 15), (80, 24), (95, 30), (96, 30), (131, 30), (187, 46), (300, 80))


def last_column(line):
    """The rightmost terminal column a rendered line reaches."""
    column = furthest = 0
    for token in re.findall(r'\x1b\[\d+C|\x1b\[[0-9;]*[mJH]|.|\r', line):
        if token == '\r':
            column = 0
        elif token[0] == '\x1b':
            column += int(token[2:-1]) if token.endswith('C') else 0
        else:
            column += _char_width(token)
        furthest = max(furthest, column)
    return furthest


def entry(kind, content, **extra):
    return json.dumps(dict({'type': kind, 'content': content}, **extra))


class OrbitTestCase(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.path = Path(tmp.name)

    def write(self, *lines):
        log = self.path / '.system_generated' / 'logs' / 'transcript.jsonl'
        log.parent.mkdir(parents=True, exist_ok=True)
        log.write_text('\n'.join(lines), encoding='utf-8')
        return log

    def session(self, **changes):
        return dict({'id': 'abcdef123456', 'prompt': 'Savol 日本語\n' * 30, 'path': self.path, 'relative': 'now',
                     'tag': 'ish', 'pinned': True}, **changes)

    @staticmethod
    def rendered(size, function, *args, **kwargs):
        out = io.StringIO()
        with mock.patch('shutil.get_terminal_size', return_value=os.terminal_size(size)), \
             contextlib.redirect_stdout(out):
            function(*args, **kwargs)
        return out.getvalue().split('\n')


class LayoutTest(OrbitTestCase):
    def test_every_view_fits_every_terminal(self):
        self.write(entry('USER_INPUT', 'hello ' * 200), entry('PLANNER_RESPONSE', 'x' * 900))
        rule = {'name': 'n' * 80, 'description': 'd ' * 200, 'is_installed': True}
        for size in SIZES:
            with mock.patch('shutil.get_terminal_size', return_value=os.terminal_size(size)):
                count = min(15, orbit_table.rows_that_fit())
            for n in (0, 1, count):
                for lines in (
                    self.rendered(size, print_beautiful_table, [self.session()] * n, n, 0, 1, 1, selected_idx=0),
                    self.rendered(size, print_accounts_table, ['a' * 300] * n, 'a' * 300, 0),
                    self.rendered(size, print_rules_table, [rule] * n, 0),
                ):
                    # The update notice and the prompt follow on two more lines
                    self.assertLessEqual(len(lines) - 1 + 2, size[1], (size, n))
                    for line in lines:
                        self.assertLessEqual(last_column(line), size[0], (size, n, line))

    def test_header_shrinks_to_the_room_it_gets(self):
        self.assertEqual(len(orbit_header('t', 's', 187, 20)), SCENE_HEIGHT)
        self.assertEqual(len(orbit_header('t', 's', 80, 20)), LOGO_HEIGHT)
        self.assertEqual(len(orbit_header('t', 's', 187, SCENE_HEIGHT - 1)), LOGO_HEIGHT)
        self.assertEqual(len(orbit_header('t', 's', 187, 2)), 2)

    def test_empty_search_explains_itself(self):
        out = '\n'.join(self.rendered((187, 46), print_beautiful_table, [], 0, 0, 1, 0, search_query='zzz'))
        self.assertIn('zzz', out)
        self.assertIn('Nothing matches', out)

    def test_canvas_leaves_undrawn_cells_empty(self):
        canvas = Canvas(3, 1)
        canvas.pixels([[None, (1, 2, 3)], [None, None]], 0, 0)
        canvas.put(0, 99, 'x', '')
        self.assertEqual(re.sub(r'\x1b\[[0-9;]*m', '', canvas.lines()[0]), ' ▀ ')
        self.assertNotIn('48;2', canvas.lines()[0])


class PreviewTest(OrbitTestCase):
    def test_latest_messages(self):
        self.write(
            'cut in half"}', '[1]',
            entry('USER_INPUT', '<USER_REQUEST>\nfix  it\n</USER_REQUEST>\n<ADDITIONAL_METADATA>time</ADDITIONAL_METADATA>'),
            entry('PLANNER_RESPONSE', None), entry('PLANNER_RESPONSE', 'looking'), entry('GENERIC', 'tool output'),
            entry('PLANNER_RESPONSE', '**Done**\x1b[2J'),
        )
        self.assertEqual(agy_session.read_preview(self.path), (('user', 'fix it'), ('assistant', 'Done')))

    def test_reads_only_the_end_of_large_files(self):
        self.write(entry('USER_INPUT', 'old'), entry('GENERIC', 'x' * 600 * 1024), entry('USER_INPUT', 'new'))
        self.assertEqual(agy_session.read_preview(self.path), (('user', 'new'),))

    def test_missing_transcript(self):
        self.assertEqual(agy_session.read_preview(self.path / 'nope'), ())


class PagingTest(OrbitTestCase):
    def test_pages_follow_the_terminal_height(self):
        sessions = [self.session(id=f'id{i}') for i in range(30)]
        keys = iter(['\x1b[C', '\x1b[A', 'q'])
        with mock.patch('sys.argv', ['agyhub']), \
             mock.patch('shutil.get_terminal_size', return_value=os.terminal_size((80, 24))), \
             mock.patch.object(cli, 'load_language'), mock.patch.object(cli, 'UpdateCheck') as update, \
             mock.patch.object(cli, 'get_sessions', return_value=sessions), \
             mock.patch.object(cli, 'read_key', side_effect=lambda **_: next(keys)), \
             mock.patch.object(cli, 'print_beautiful_table') as table, contextlib.redirect_stdout(io.StringIO()):
            update.return_value.start.return_value.version = None
            size = orbit_table.rows_that_fit()
            cli.main()
        shown = [(call[1]['start_idx'], call[1]['selected_idx']) for call in table.call_args_list]
        self.assertLess(size, 15)
        # Next page, then up from its first row to the last row of the first page
        self.assertEqual(shown, [(0, 0), (size, 0), (0, size - 1)])


if __name__ == '__main__':
    unittest.main()
