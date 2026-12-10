import unittest
from unittest import mock

from agyhub import cli


class SelectUnknownSessionTest(unittest.TestCase):
    """`agyhub <id>` with an id that matches no session must exit 1 cleanly.

    Regression: function-local `import sys` statements inside main() made `sys`
    a local name, so this branch raised UnboundLocalError instead of exiting.
    """

    @mock.patch("builtins.print")
    @mock.patch("sys.argv", ["agyhub", "does-not-exist"])
    @mock.patch.object(cli, "resolve_session_selection", return_value=None)
    @mock.patch.object(cli, "get_sessions", return_value=[])
    @mock.patch.object(cli, "check_update_in_background")
    def test_unknown_selection_exits_with_code_1(self, *_mocks):
        with self.assertRaises(SystemExit) as ctx:
            cli.main()
        self.assertEqual(ctx.exception.code, 1)


if __name__ == "__main__":
    unittest.main()
