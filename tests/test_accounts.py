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

from agychat import cli
from agychat.core import accounts
from agychat.ui.accounts_table import print_accounts_table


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
        self.assertIn(long_email, buf.getvalue())

    def test_cli_accounts_limits_branch_not_shadowed(self):
        # Verify 'c' key in ACCOUNTS mode actually calls print_account_status()
        keys = iter(["a", "c", " ", "q", "q"])
        with mock.patch.object(sys, "argv", ["agychat"]), \
             mock.patch("sys.stdout", new_callable=io.StringIO), \
             mock.patch("agychat.cli.load_language"), \
             mock.patch("agychat.cli.get_sessions", return_value=[{
                 "id": "12345678", "mtime": 0, "relative": "now", "prompt": "hi", "path": None, "pinned": False, "tag": None
             }]), \
             mock.patch("agychat.cli.print_beautiful_table"), \
             mock.patch("agychat.cli.print_accounts_table"), \
             mock.patch("agychat.cli.get_saved_accounts", return_value=[]), \
             mock.patch("agychat.cli.get_current_account", return_value=None), \
             mock.patch("agychat.cli.read_key", side_effect=lambda: next(keys)), \
             mock.patch("agychat.cli.print_account_status") as mock_status, \
             mock.patch("threading.Thread"):
            cli.main()
        mock_status.assert_called_once()


if __name__ == "__main__":
    unittest.main()
