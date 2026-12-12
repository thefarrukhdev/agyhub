import builtins
import io
import json
import os
import subprocess
import sys
import tempfile
import types
import unittest
from unittest import mock

from agyhub import cli
from agyhub.core import accounts, session
from agyhub.ui.accounts_table import print_accounts_table


class _FakeEnvMixin:
    def setUp(self):
        self._tmpdir = tempfile.TemporaryDirectory()
        base = self._tmpdir.name
        self._orig_paths = (
            accounts.GEMINI_DIR,
            accounts.TOKEN_STORE,
            accounts.IDE_CRED_FILE,
            accounts.CLI_CRED_FILE,
            accounts.VSCODE_DB_PATH,
        )
        accounts.GEMINI_DIR = os.path.join(base, ".gemini")
        accounts.TOKEN_STORE = os.path.join(accounts.GEMINI_DIR, "oauth_tokens.json")
        accounts.IDE_CRED_FILE = os.path.join(base, "ide", "credentials.json")
        accounts.CLI_CRED_FILE = os.path.join(accounts.GEMINI_DIR, "antigravity-cli", "antigravity-oauth-token")
        accounts.VSCODE_DB_PATH = os.path.join(base, "vscode", "state.vscdb")

    def tearDown(self):
        (
            accounts.GEMINI_DIR,
            accounts.TOKEN_STORE,
            accounts.IDE_CRED_FILE,
            accounts.CLI_CRED_FILE,
            accounts.VSCODE_DB_PATH,
        ) = self._orig_paths
        self._tmpdir.cleanup()


class AccountDetectionAndSaveTests(_FakeEnvMixin, unittest.TestCase):
    def test_agy_14_plus_id_token_email_from_secret_tool(self):
        payload = {
            "token": {
                "access_token": "ya29.test",
                "token_type": "Bearer",
                "refresh_token": "1//refresh",
                "expiry": "2026-12-01T00:00:00Z",
            },
            "auth_method": "consumer",
            "id_token_email": "bekzod@gmail.com",
        }
        fake_res = subprocess.CompletedProcess(
            args=["secret-tool"], returncode=0, stdout=json.dumps(payload), stderr=""
        )
        with mock.patch("shutil.which", side_effect=lambda name: "/usr/bin/secret-tool" if name == "secret-tool" else None), \
             mock.patch("subprocess.run", return_value=fake_res):
            self.assertEqual(accounts.get_current_email(), "bekzod@gmail.com")
            ok, msg = accounts.save_current_account()
            self.assertTrue(ok, msg)
            self.assertIn("bekzod@gmail.com", msg)
            saved = accounts.load_saved_tokens()
            self.assertIn("bekzod@gmail.com", saved)
            self.assertEqual(saved["bekzod@gmail.com"]["cli_format"]["id_token_email"], "bekzod@gmail.com")

    def test_keyring_fallback_when_secret_tool_and_secretstorage_missing(self):
        payload = {
            "token": {"access_token": "a", "token_type": "Bearer", "refresh_token": "r", "expiry": ""},
            "id_token_email": "ubuntu@example.com",
        }
        fake_keyring = types.SimpleNamespace(
            get_password=mock.MagicMock(return_value=json.dumps(payload)),
            set_password=mock.MagicMock(),
            delete_password=mock.MagicMock(),
        )
        real_import = builtins.__import__

        def guarded_import(name, *args, **kwargs):
            if name == "secretstorage":
                raise ModuleNotFoundError("No module named 'secretstorage'")
            if name == "keyring":
                return fake_keyring
            return real_import(name, *args, **kwargs)

        with mock.patch("shutil.which", return_value=None), \
             mock.patch("builtins.__import__", side_effect=guarded_import):
            self.assertEqual(accounts.get_current_email(), "ubuntu@example.com")
            ok, msg = accounts.save_current_account()
            self.assertTrue(ok, msg)
            self.assertEqual(accounts.get_saved_accounts(), ["ubuntu@example.com"])

    def test_macos_security_cli_hex_and_plain_json(self):
        payload = {
            "token": {"access_token": "mac", "token_type": "Bearer", "refresh_token": "r", "expiry": ""},
            "id_token_email": "macuser@gmail.com",
        }
        hex_stdout = json.dumps(payload).encode("utf-8").hex()
        fake_res = subprocess.CompletedProcess(
            args=["security"], returncode=0, stdout=hex_stdout, stderr=""
        )
        with mock.patch.object(sys, "platform", "darwin"), \
             mock.patch("shutil.which", side_effect=lambda name: "/usr/bin/security" if name == "security" else None), \
             mock.patch("subprocess.run", return_value=fake_res):
            tok, err = accounts._read_keyring_token_with_reason()
            self.assertEqual(err, "")
            self.assertEqual(accounts.get_cli_email(tok), "macuser@gmail.com")

    def test_diagnostic_message_when_all_keyring_backends_unavailable(self):
        real_import = builtins.__import__

        def no_keyring_import(name, *args, **kwargs):
            if name in ("secretstorage", "keyring"):
                raise ModuleNotFoundError(f"No module named '{name}'")
            return real_import(name, *args, **kwargs)

        with mock.patch("shutil.which", return_value=None), \
             mock.patch("builtins.__import__", side_effect=no_keyring_import):
            ok, msg = accounts.save_current_account()
            self.assertFalse(ok)
            self.assertIn("Keyring check failed", msg)

    def test_clean_message_when_keyring_works_but_not_logged_in(self):
        fake_res = subprocess.CompletedProcess(
            args=["secret-tool"], returncode=1, stdout="", stderr=""
        )
        real_import = builtins.__import__

        def no_python_keyring(name, *args, **kwargs):
            if name in ("secretstorage", "keyring"):
                raise ModuleNotFoundError(f"No module named '{name}'")
            return real_import(name, *args, **kwargs)

        with mock.patch("shutil.which", side_effect=lambda name: "/usr/bin/secret-tool" if name == "secret-tool" else None), \
             mock.patch("subprocess.run", return_value=fake_res), \
             mock.patch("builtins.__import__", side_effect=no_python_keyring):
            ok, msg = accounts.save_current_account()
            self.assertFalse(ok)
            self.assertIn("Please log in first", msg)

    def test_switch_fails_loudly_if_active_keyring_cannot_be_updated(self):
        accounts.save_tokens({
            "second@gmail.com": {
                "email": "second@gmail.com",
                "cli_format": {
                    "token": {"access_token": "tok2", "refresh_token": "r2", "expiry": "2026-12-01T00:00:00Z"},
                    "id_token_email": "second@gmail.com",
                },
            }
        })
        existing = {
            "token": {"access_token": "tok1", "refresh_token": "r1"},
            "id_token_email": "first@gmail.com",
        }
        with mock.patch.object(accounts, "_read_keyring_token_with_reason", return_value=(existing, "")), \
             mock.patch.object(accounts, "_write_keyring_token_with_reason", return_value=(False, "keyring locked")):
            ok, msg = accounts.switch_account("second@gmail.com")
            self.assertFalse(ok)
            self.assertIn("keyring locked", msg)

    def test_add_account_from_raw_token_supports_cli_ide_and_entry_formats(self):
        cli_json = json.dumps({
            "token": {"access_token": "a1", "refresh_token": "r1", "expiry": "2026-12-01T00:00:00Z"},
            "id_token_email": "cli@gmail.com",
        })
        ok1, _ = accounts.add_account_from_raw_token(cli_json)
        self.assertTrue(ok1)

        ide_json = json.dumps({
            "email": "ide@gmail.com",
            "credentials": {"access_token": "a2", "refresh_token": "r2", "expiry_date": 1800000000000},
        })
        ok2, _ = accounts.add_account_from_raw_token(ide_json)
        self.assertTrue(ok2)

        entry_json = json.dumps({
            "email": "entry@gmail.com",
            "cli_format": {"token": {"access_token": "a3", "refresh_token": "r3", "expiry": ""}},
            "ide_format": {"email": "entry@gmail.com", "credentials": {"access_token": "a3"}},
        })
        ok3, _ = accounts.add_account_from_raw_token(entry_json)
        self.assertTrue(ok3)

        saved = accounts.load_saved_tokens()
        self.assertEqual(set(saved.keys()), {"cli@gmail.com", "ide@gmail.com", "entry@gmail.com"})
        self.assertEqual(saved["ide@gmail.com"]["cli_format"]["id_token_email"], "ide@gmail.com")
        self.assertEqual(saved["entry@gmail.com"]["cli_format"]["id_token_email"], "entry@gmail.com")
        self.assertNotIn("expiry", saved["entry@gmail.com"]["cli_format"]["token"])

    def test_synthesize_cli_from_ide_omits_empty_expiry(self):
        ide = {"email": "noexp@gmail.com", "credentials": {"access_token": "tok", "refresh_token": "ref"}}
        cli_fmt = accounts.synthesize_cli_from_ide(ide)
        self.assertNotIn("expiry", cli_fmt["token"])
        self.assertEqual(cli_fmt["id_token_email"], "noexp@gmail.com")


class LimitsAndUsageTests(_FakeEnvMixin, unittest.TestCase):
    def test_parse_usage_output_tsv_and_space_aligned(self):
        tsv = (
            "Gemini Models\tWeekly Limit Remaining\t28%\t2026-12-03T09:11:18Z\n"
            "Claude and GPT models\tFive Hour Limit Remaining\t0%\t2026-11-28T16:10:31Z\n"
        )
        parsed_tsv = accounts._parse_usage_output(tsv)
        self.assertEqual(parsed_tsv["Gemini Models"][0]["pct"], 28.0)
        self.assertEqual(parsed_tsv["Claude and GPT models"][0]["pct"], 0.0)

        tty_like = (
            "Quota:\n"
            "Gemini Models          Weekly Limit Remaining     57%  2026-12-03 14:11 +05\n"
            "Claude and GPT models  Five Hour Limit Remaining  100%  2026-11-28 21:10 +05\n"
        )
        parsed_tty = accounts._parse_usage_output(tty_like)
        self.assertEqual(parsed_tty["Gemini Models"][0]["pct"], 57.0)
        self.assertEqual(parsed_tty["Claude and GPT models"][0]["pct"], 100.0)

    def test_compact_refresh_handles_refreshes_soon_without_mangling(self):
        self.assertEqual(accounts._compact_refresh("refreshes soon"), "soon")
        self.assertEqual(accounts._compact_refresh("Refreshes in 167h 5m"), "167h")
        self.assertEqual(accounts._compact_refresh("Refreshes in 42m"), "42m")
        self.assertEqual(accounts._compact_refresh(""), "-")

    def test_print_account_status_restores_state_on_interrupt_and_ignores_login_noise(self):
        accounts.save_tokens({
            "a@gmail.com": {"email": "a@gmail.com", "cli_format": {"token": {"access_token": "1"}, "id_token_email": "a@gmail.com"}},
            "b@gmail.com": {"email": "b@gmail.com", "cli_format": {"token": {"access_token": "2"}, "id_token_email": "b@gmail.com"}},
        })
        orig = {"token": {"access_token": "orig"}, "id_token_email": "orig@gmail.com"}

        # First call returns valid TSV even though stderr contains the word 'login';
        # Second call simulates Ctrl+C (KeyboardInterrupt).
        calls = [
            (0, "Gemini Models\tFive Hour Limit Remaining\t80%\t2026-12-03T09:11:18Z\n", "Starting refresh after login", False),
            KeyboardInterrupt(),
        ]

        def fake_usage(_bin, timeout=25):
            nxt = calls.pop(0)
            if isinstance(nxt, BaseException):
                raise nxt
            return nxt

        buf = io.StringIO()
        with mock.patch.object(accounts, "_find_agy_binary", return_value="/usr/bin/agy"), \
             mock.patch.object(accounts, "get_keyring_token", return_value=orig), \
             mock.patch.object(accounts, "get_current_email", return_value="orig@gmail.com"), \
             mock.patch.object(accounts, "set_active_email"), \
             mock.patch.object(accounts, "_run_agy_usage", side_effect=fake_usage), \
             mock.patch.object(accounts, "_restore_account_state") as mock_restore, \
             mock.patch("sys.stdout", buf):
            accounts.print_account_status()

        out = buf.getvalue()
        self.assertIn("80%", out)
        self.assertIn("Restoring active account", out)
        mock_restore.assert_called_once()
        self.assertEqual(mock_restore.call_args[0][0], orig)

    def test_run_agy_usage_aborts_immediately_on_auth_prompt(self):
        # Run a real tiny Python subprocess printing the auth URL and sleeping 30s;
        # verify _run_agy_usage detects it and returns in < 3s instead of timing out.
        script = (
            "import sys, time; "
            "print('Authentication required: https://accounts.google.com/o/oauth2/auth', flush=True); "
            "time.sleep(30)"
        )
        real_popen = subprocess.Popen
        t0 = accounts.time.monotonic()
        with mock.patch.object(
            accounts.subprocess,
            "Popen",
            side_effect=lambda _cmd, **kw: real_popen([sys.executable, "-c", script], **kw),
        ):
            _rc, stdout, _stderr, auth_failed = accounts._run_agy_usage("/fake/agy", timeout=20)
        elapsed = accounts.time.monotonic() - t0
        self.assertTrue(auth_failed)
        self.assertIn("accounts.google.com", stdout)
        self.assertLess(elapsed, 3.0)


class CliAndUiRegressionTests(unittest.TestCase):
    def test_read_multiline_json_input(self):
        pretty = json.dumps({"id_token_email": "user@gmail.com", "token": {"access_token": "abc"}}, indent=2)
        lines = iter(pretty.splitlines())
        with mock.patch("builtins.input", side_effect=lambda: next(lines)):
            parsed = cli._read_multiline_json_input()
        self.assertEqual(json.loads(parsed)["id_token_email"], "user@gmail.com")

    def test_accounts_table_long_email_safe(self):
        long_email = "a" * 120 + "@example.com"
        buf = io.StringIO()
        with mock.patch("sys.stdout", buf):
            print_accounts_table([long_email], long_email, 0)
        row = next(line for line in buf.getvalue().split("\n") if "aaaa" in line)
        self.assertIn("…", row)

    def test_cli_accounts_limits_branch_not_shadowed(self):
        # Verify 'c' key in ACCOUNTS mode actually calls print_account_status()
        keys = iter(["a", "c", " ", "q", "q"])
        with mock.patch.object(sys, "argv", ["agyhub"]), \
             mock.patch("sys.stdout", new_callable=io.StringIO), \
             mock.patch("agyhub.cli.load_language"), \
             mock.patch("agyhub.cli.get_sessions", return_value=[{
                 "id": "12345678", "mtime": 0, "relative": "now", "prompt": "hi", "path": None, "pinned": False, "tag": None
             }]), \
             mock.patch("agyhub.cli.print_beautiful_table"), \
             mock.patch("agyhub.cli.print_accounts_table"), \
             mock.patch("agyhub.cli.get_saved_accounts", return_value=[]), \
             mock.patch("agyhub.cli.get_current_account", return_value=None), \
             mock.patch("agyhub.cli.read_key", side_effect=lambda **_: next(keys)), \
             mock.patch("agyhub.cli.print_account_status") as mock_status, \
             mock.patch("threading.Thread"):
            cli.main()
        mock_status.assert_called_once()

    def test_cli_chats_c_key_checks_limits_and_opens_accounts(self):
        keys = iter(["c", " ", "q", "q"])
        with mock.patch.object(sys, "argv", ["agyhub"]), \
             mock.patch("sys.stdout", new_callable=io.StringIO), \
             mock.patch("agyhub.cli.load_language"), \
             mock.patch("agyhub.cli.get_sessions", return_value=[{
                 "id": "12345678", "mtime": 0, "relative": "now", "prompt": "hi", "path": None, "pinned": False, "tag": None
             }]), \
             mock.patch("agyhub.cli.print_beautiful_table"), \
             mock.patch("agyhub.cli.print_accounts_table") as mock_acct_tbl, \
             mock.patch("agyhub.cli.get_saved_accounts", return_value=[]), \
             mock.patch("agyhub.cli.get_current_account", return_value=None), \
             mock.patch("agyhub.cli.read_key", side_effect=lambda **_: next(keys)), \
             mock.patch("agyhub.cli.print_account_status") as mock_status, \
             mock.patch("threading.Thread"):
            cli.main()
        mock_status.assert_called_once()
        mock_acct_tbl.assert_called_once()


class AutoSwitchTests(_FakeEnvMixin, unittest.TestCase):
    def test_extract_quota_metrics_ranks_partial_zero_below_full_account(self):
        partial = {
            "Gemini Models": [{"type": "Weekly", "pct": 99.0}, {"type": "Five Hour", "pct": 97.0}],
            "Claude and GPT models": [{"type": "Weekly", "pct": 50.0}, {"type": "Five Hour", "pct": 0.0}],
        }
        full = {
            "Gemini Models": [{"type": "Weekly", "pct": 100.0}, {"type": "Five Hour", "pct": 100.0}],
            "Claude and GPT models": [{"type": "Weekly", "pct": 100.0}, {"type": "Five Hour", "pct": 100.0}],
        }
        p_overall, p_groups = accounts._extract_quota_metrics(partial)
        f_overall, f_groups = accounts._extract_quota_metrics(full)
        self.assertEqual(p_groups, {"gemini": 97.0, "claude": 0.0})
        self.assertEqual(f_groups, {"gemini": 100.0, "claude": 100.0})
        self.assertLess(p_overall, f_overall)

    def test_auto_switch_does_not_self_rotate_with_single_account(self):
        accounts.save_tokens({
            "only@gmail.com": {"email": "only@gmail.com", "cli_format": {"token": {"access_token": "1"}, "id_token_email": "only@gmail.com"}},
        })
        with mock.patch.object(accounts, "get_current_email", return_value="only@gmail.com"):
            ok, msg = accounts.auto_switch_account(verify_quota=False)
        self.assertFalse(ok)
        self.assertIn("No other saved accounts", msg)

    def test_auto_switch_verifies_live_quota_skips_zero_and_restores_on_failure(self):
        accounts.save_tokens({
            "curr@gmail.com": {"email": "curr@gmail.com", "last_limit": 100.0, "cli_format": {"token": {"access_token": "c"}, "id_token_email": "curr@gmail.com"}},
            "zero@gmail.com": {"email": "zero@gmail.com", "last_limit": 90.0, "cli_format": {"token": {"access_token": "z"}, "id_token_email": "zero@gmail.com"}},
            "good@gmail.com": {"email": "good@gmail.com", "last_limit": 80.0, "cli_format": {"token": {"access_token": "g"}, "id_token_email": "good@gmail.com"}},
        })
        orig = {"token": {"access_token": "c"}, "id_token_email": "curr@gmail.com"}
        activated = []

        def fake_set_active(em):
            activated.append(em)

        def fake_usage(_bin, timeout=15):
            em = activated[-1]
            if em == "zero@gmail.com":
                # Gemini available, Claude exhausted!
                return 0, "Gemini Models\tFive Hour Limit Remaining\t95%\t2026-12-03T09:00:00Z\nClaude and GPT models\tFive Hour Limit Remaining\t0%\t2026-12-03T09:00:00Z\n", "", False
            return 0, "Gemini Models\tFive Hour Limit Remaining\t80%\t2026-12-03T09:00:00Z\nClaude and GPT models\tFive Hour Limit Remaining\t60%\t2026-12-03T09:00:00Z\n", "", False

        with mock.patch.object(accounts, "_find_agy_binary", return_value="/usr/bin/agy"), \
             mock.patch.object(accounts, "get_current_email", return_value="curr@gmail.com"), \
             mock.patch.object(accounts, "get_keyring_token", return_value=orig), \
             mock.patch.object(accounts, "set_active_email", side_effect=fake_set_active), \
             mock.patch.object(accounts, "_run_agy_usage", side_effect=fake_usage):
            ok, msg = accounts.auto_switch_account(model_group="claude", verify_quota=True)

        self.assertTrue(ok, msg)
        self.assertIn("good@gmail.com", msg)
        self.assertEqual(activated[-1], "good@gmail.com")
        saved = accounts.load_saved_tokens()
        self.assertIn("exhausted_at", saved["curr@gmail.com"])
        self.assertIn("exhausted_at", saved["zero@gmail.com"])
        self.assertNotIn("exhausted_at", saved["good@gmail.com"])

    def test_auto_switch_restores_original_account_when_all_exhausted(self):
        accounts.save_tokens({
            "curr@gmail.com": {"email": "curr@gmail.com", "last_limit": 50.0, "cli_format": {"token": {"access_token": "c"}, "id_token_email": "curr@gmail.com"}},
            "other@gmail.com": {"email": "other@gmail.com", "last_limit": 50.0, "cli_format": {"token": {"access_token": "o"}, "id_token_email": "other@gmail.com"}},
        })
        orig = {"token": {"access_token": "c"}, "id_token_email": "curr@gmail.com"}

        with mock.patch.object(accounts, "_find_agy_binary", return_value="/usr/bin/agy"), \
             mock.patch.object(accounts, "get_current_email", return_value="curr@gmail.com"), \
             mock.patch.object(accounts, "get_keyring_token", return_value=orig), \
             mock.patch.object(accounts, "set_active_email"), \
             mock.patch.object(accounts, "_run_agy_usage", return_value=(1, "", "Authentication required", True)), \
             mock.patch.object(accounts, "_restore_account_state") as mock_restore:
            ok, msg = accounts.auto_switch_account(verify_quota=True)

        self.assertFalse(ok)
        self.assertIn("exhausted", msg.lower())
        mock_restore.assert_called_once()
        self.assertEqual(mock_restore.call_args[0][0], orig)

    def test_live_log_watcher_switches_on_executor_429_and_resumes_conversation(self):
        # First spawned fake agy writes a monitor 429 (must be ignored!) then executor 429 (must trigger switch),
        # then waits until terminated by watcher; second spawned agy verifies --conversation <uuid> and exits 0.
        accounts.save_tokens({
            "a@gmail.com": {"email": "a@gmail.com", "cli_format": {"token": {"access_token": "a"}, "id_token_email": "a@gmail.com"}},
            "b@gmail.com": {"email": "b@gmail.com", "cli_format": {"token": {"access_token": "b"}, "id_token_email": "b@gmail.com"}},
        })
        conv_id = "a05c6066-c89f-428d-9a19-e1eaf4796c04"
        first_script = (
            "import sys, time; "
            "lp = sys.argv[1]; "
            f"open(lp, 'a').write('applyAuthResult: email=a@gmail.com, authMethod=consumer\\n' "
            f"+ 'Propagating selected model override to backend: label=\"Claude Opus\"\\n' "
            f"+ 'Forwarding user message to conversation {conv_id}\\n' "
            "+ 'Monitor severe_internal_risks_agy FINISHED: reason=\"RESOURCE_EXHAUSTED (code 429)\"\\n'); "
            "time.sleep(0.4); "
            "open(lp, 'a').write('E1128 18:54:22 errorreport.go:282] agent executor error: generating and executing: transport error (ResourceExhausted, HTTP 429): Individual quota reached.\\n'); "
            "time.sleep(10)"
        )
        second_script = "import sys; sys.exit(0)"
        seen_cmds = []
        real_popen = subprocess.Popen

        def fake_popen(cmd, **kw):
            seen_cmds.append(list(cmd))
            lp = cmd[cmd.index("--log-file") + 1]
            if len(seen_cmds) == 1:
                return real_popen([sys.executable, "-c", first_script, lp], **kw)
            return real_popen([sys.executable, "-c", second_script], **kw)

        buf = io.StringIO()
        with mock.patch.object(accounts, "_find_agy_binary", return_value="/fake/agy"), \
             mock.patch.object(accounts, "auto_switch_account", return_value=(True, "Auto-switched to b@gmail.com (Claude/GPT 100%)")) as mock_switch, \
             mock.patch("subprocess.Popen", side_effect=fake_popen), \
             mock.patch("sys.stdout", buf):
            session._run_agy_with_retry(["agy"], auto_switch=True)

        self.assertEqual(len(seen_cmds), 2)
        self.assertIn("--conversation", seen_cmds[1])
        self.assertIn(conv_id, seen_cmds[1])
        mock_switch.assert_called_once_with(
            model_group="claude",
            verify_quota=True,
            exhausted_email="a@gmail.com",
        )
        self.assertIn("Auto-switched to b@gmail.com", buf.getvalue())


if __name__ == "__main__":
    unittest.main()
