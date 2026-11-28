import argparse
import base64
from contextlib import closing
import json
import os
import re
import shutil
import subprocess
import sys
import threading
import time
from datetime import datetime, timezone
from typing import List, Dict, Tuple, Optional

# ─── Constants ────────────────────────────────────────────────────────────────
GEMINI_DIR       = os.path.expanduser("~/.gemini")
TOKEN_STORE      = os.path.join(GEMINI_DIR, "oauth_tokens.json")
IDE_CRED_FILE    = os.path.expanduser("~/.cache/google-vscode-extension/auth/credentials.json")
CLI_CRED_FILE    = os.path.expanduser("~/.gemini/antigravity-cli/antigravity-oauth-token")
VSCODE_DB_PATH   = os.path.expanduser("~/.config/Antigravity IDE/User/globalStorage/state.vscdb")
KEYRING_SERVICE  = "gemini"
KEYRING_USERNAME = "antigravity"

_DEFAULT_IDE_CRED_FILE = IDE_CRED_FILE
_DEFAULT_CLI_CRED_FILE = CLI_CRED_FILE
_DEFAULT_VSCODE_DB_PATH = VSCODE_DB_PATH
_EXTRA_CLI_CRED_FILES = [
    os.path.expanduser("~/.gemini/antigravity-cli/jetski-standalone-oauth-token"),
    os.path.expanduser("~/.gemini/jetski-standalone-oauth-token"),
]
# ──────────────────────────────────────────────────────────────────────────────


def setup_environment() -> None:
    os.makedirs(GEMINI_DIR, mode=0o700, exist_ok=True)
    if os.path.exists(TOKEN_STORE):
        try:
            os.chmod(TOKEN_STORE, 0o600)
        except Exception:
            pass


def extract_email_from_jwt(id_token: str) -> str:
    if not id_token:
        return ""
    try:
        parts = id_token.split(".")
        if len(parts) < 2:
            return ""
        payload = parts[1]
        payload += "=" * (-len(payload) % 4)
        data = json.loads(base64.b64decode(payload))
        return data.get("email", "")
    except Exception:
        return ""


def get_ide_email(cred: Optional[dict]) -> str:
    if not cred or not isinstance(cred, dict):
        return ""
    return cred.get("email") or extract_email_from_jwt(cred.get("credentials", {}).get("id_token", ""))


def get_cli_email(cred: Optional[dict]) -> str:
    if not cred or not isinstance(cred, dict):
        return ""
    email = cred.get("id_token_email") or cred.get("email")
    if email:
        return email
    jwt_email = extract_email_from_jwt(cred.get("id_token", ""))
    if jwt_email:
        return jwt_email
    tok = cred.get("token")
    if isinstance(tok, dict):
        tok_email = tok.get("id_token_email") or tok.get("email")
        if tok_email:
            return tok_email
    return ""


def load_saved_tokens() -> dict:
    if os.path.exists(TOKEN_STORE):
        try:
            with open(TOKEN_STORE, "r", encoding="utf-8") as f:
                return json.load(f)
        except Exception:
            pass
    return {}


def save_tokens(tokens: dict) -> None:
    setup_environment()
    tmp = f"{TOKEN_STORE}.tmp"
    open(tmp, "a").close()
    try:
        os.chmod(tmp, 0o600)
    except Exception:
        pass
    with open(tmp, "w", encoding="utf-8") as f:
        json.dump(tokens, f, indent=4)
    os.replace(tmp, TOKEN_STORE)


def read_json_file(path: str) -> Optional[dict]:
    if os.path.exists(path):
        try:
            with open(path, "r", encoding="utf-8") as f:
                return json.load(f)
        except Exception:
            pass
    return None


def write_json_file(path: str, data: dict) -> None:
    os.makedirs(os.path.dirname(path), mode=0o700, exist_ok=True)
    tmp = f"{path}.tmp"
    open(tmp, "a").close()
    try:
        os.chmod(tmp, 0o600)
    except Exception:
        pass
    with open(tmp, "w", encoding="utf-8") as f:
        json.dump(data, f, indent=4)
    os.replace(tmp, path)


def _cli_read_paths() -> List[str]:
    paths = [CLI_CRED_FILE]
    if CLI_CRED_FILE == _DEFAULT_CLI_CRED_FILE:
        paths.extend(_EXTRA_CLI_CRED_FILES)
    return list(dict.fromkeys(paths))


def _ide_read_paths() -> List[str]:
    paths = [IDE_CRED_FILE]
    if IDE_CRED_FILE == _DEFAULT_IDE_CRED_FILE:
        xdg_cache = os.environ.get("XDG_CACHE_HOME")
        if xdg_cache:
            paths.append(os.path.join(xdg_cache, "google-vscode-extension", "auth", "credentials.json"))
        if sys.platform == "darwin":
            paths.append(os.path.expanduser("~/Library/Caches/google-vscode-extension/auth/credentials.json"))
        elif sys.platform == "win32":
            local_app = os.environ.get("LOCALAPPDATA")
            if local_app:
                paths.append(os.path.join(local_app, "google-vscode-extension", "auth", "credentials.json"))
    return list(dict.fromkeys(paths))


def _read_first_json(paths: List[str]) -> Optional[dict]:
    for path in paths:
        data = read_json_file(path)
        if data is not None:
            return data
    return None


def clear_ide_cache() -> None:
    paths = [VSCODE_DB_PATH]
    if VSCODE_DB_PATH == _DEFAULT_VSCODE_DB_PATH:
        if sys.platform == "darwin":
            paths.append(os.path.expanduser("~/Library/Application Support/Antigravity IDE/User/globalStorage/state.vscdb"))
        elif sys.platform == "win32":
            appdata = os.environ.get("APPDATA")
            if appdata:
                paths.append(os.path.join(appdata, "Antigravity IDE", "User", "globalStorage", "state.vscdb"))
    for path in dict.fromkeys(paths):
        if os.path.exists(path):
            try:
                os.remove(path)
            except Exception:
                pass


# ─── Keyring Helpers ──────────────────────────────────────────────────────────

def _decode_secret_json(raw: str) -> Optional[dict]:
    """Parse JSON from a keyring entry, handling macOS `security -w` hex encoding."""
    text = raw.strip()
    if not text:
        return None
    try:
        parsed = json.loads(text)
        return parsed if isinstance(parsed, dict) else None
    except json.JSONDecodeError:
        if len(text) % 2 == 0 and all(c in "0123456789abcdefABCDEF" for c in text):
            decoded = bytes.fromhex(text).decode("utf-8")
            parsed = json.loads(decoded)
            return parsed if isinstance(parsed, dict) else None
        raise


def _clear_secretstorage_items() -> None:
    """Remove matching Antigravity items via SecretService so duplicates cannot linger."""
    try:
        import secretstorage
        with closing(secretstorage.dbus_init()) as bus:
            collection = secretstorage.get_default_collection(bus)
            if collection.is_locked():
                collection.unlock()
            for item in list(collection.search_items({"service": KEYRING_SERVICE, "username": KEYRING_USERNAME})):
                try:
                    item.delete()
                except Exception:
                    pass
    except Exception:
        pass


def _read_keyring_token_with_reason() -> Tuple[Optional[dict], str]:
    """Read token from OS keyring, returning `(token_dict, error_reason)`."""
    backend_queried = False
    errors: List[str] = []

    # 1. Linux secret-tool CLI (zero Python dependencies)
    if shutil.which("secret-tool"):
        try:
            res = subprocess.run(
                ["secret-tool", "lookup", "service", KEYRING_SERVICE, "username", KEYRING_USERNAME],
                capture_output=True,
                text=True,
                timeout=5,
            )
            if res.returncode == 0 and res.stdout.strip():
                parsed = _decode_secret_json(res.stdout)
                if parsed is not None:
                    return parsed, ""
            elif res.returncode == 1 and not res.stderr.strip():
                backend_queried = True
            elif res.stderr.strip():
                errors.append(f"secret-tool: {res.stderr.strip()}")
        except Exception as e:
            errors.append(f"secret-tool: {e}")

    # 2. macOS security CLI (native Keychain access)
    if sys.platform == "darwin" and shutil.which("security"):
        try:
            res = subprocess.run(
                ["security", "find-generic-password", "-s", KEYRING_SERVICE, "-a", KEYRING_USERNAME, "-w"],
                capture_output=True,
                text=True,
                timeout=5,
            )
            if res.returncode == 0 and res.stdout.strip():
                parsed = _decode_secret_json(res.stdout)
                if parsed is not None:
                    return parsed, ""
            elif res.returncode == 44:
                backend_queried = True
            elif res.stderr.strip():
                errors.append(f"security: {res.stderr.strip()}")
        except Exception as e:
            errors.append(f"security: {e}")

    # 3. Python secretstorage (Linux D-Bus SecretService)
    try:
        import secretstorage
        with closing(secretstorage.dbus_init()) as bus:
            collection = secretstorage.get_default_collection(bus)
            if collection.is_locked():
                collection.unlock()
            for item in collection.search_items({"service": KEYRING_SERVICE, "username": KEYRING_USERNAME}):
                if item.is_locked():
                    item.unlock()
                raw = item.get_secret().decode("utf-8")
                parsed = _decode_secret_json(raw)
                if parsed is not None:
                    return parsed, ""
            backend_queried = True
    except Exception as e:
        errors.append(f"secretstorage: {e}")

    # 4. Python keyring (cross-platform: Linux, macOS Keychain, Windows WinCred)
    try:
        import keyring
        raw = keyring.get_password(KEYRING_SERVICE, KEYRING_USERNAME)
        if raw:
            parsed = _decode_secret_json(raw)
            if parsed is not None:
                return parsed, ""
        backend_queried = True
    except Exception as e:
        errors.append(f"keyring: {e}")

    if backend_queried:
        return None, ""
    return None, "; ".join(errors) or "no keyring backend available"


def get_keyring_token() -> Optional[dict]:
    token, _ = _read_keyring_token_with_reason()
    return token


def _write_keyring_token_with_reason(token_data: dict) -> Tuple[bool, str]:
    """Write token to OS keyring, returning `(success, error_reason)`."""
    token_str = json.dumps(token_data)
    errors: List[str] = []

    # 1. Linux secret-tool CLI
    if shutil.which("secret-tool"):
        try:
            res = subprocess.run(
                [
                    "secret-tool",
                    "store",
                    "--label=Password for 'antigravity' on 'gemini'",
                    "service",
                    KEYRING_SERVICE,
                    "username",
                    KEYRING_USERNAME,
                ],
                input=token_str,
                text=True,
                capture_output=True,
                timeout=5,
            )
            if res.returncode == 0:
                return True, ""
            if res.stderr.strip():
                errors.append(f"secret-tool: {res.stderr.strip()}")
        except Exception as e:
            errors.append(f"secret-tool: {e}")

    # 2. macOS security CLI
    if sys.platform == "darwin" and shutil.which("security"):
        try:
            res = subprocess.run(
                [
                    "security",
                    "add-generic-password",
                    "-U",
                    "-s",
                    KEYRING_SERVICE,
                    "-a",
                    KEYRING_USERNAME,
                    "-w",
                    token_str,
                ],
                capture_output=True,
                text=True,
                timeout=5,
            )
            if res.returncode == 0:
                return True, ""
            if res.stderr.strip():
                errors.append(f"security: {res.stderr.strip()}")
        except Exception as e:
            errors.append(f"security: {e}")

    # 3. Python secretstorage
    try:
        import secretstorage
        with closing(secretstorage.dbus_init()) as bus:
            collection = secretstorage.get_default_collection(bus)
            if collection.is_locked():
                collection.unlock()
            for item in list(collection.search_items({"service": KEYRING_SERVICE, "username": KEYRING_USERNAME})):
                try:
                    item.delete()
                except Exception:
                    pass
            attributes = {"service": KEYRING_SERVICE, "username": KEYRING_USERNAME}
            collection.create_item(
                "Password for 'antigravity' on 'gemini'",
                attributes,
                token_str.encode("utf-8"),
                replace=True,
            )
            return True, ""
    except Exception as e:
        errors.append(f"secretstorage: {e}")

    # 4. Python keyring
    try:
        import keyring
        # Clear bare agy items first because python keyring attaches an extra 'application' attribute
        _clear_secretstorage_items()
        keyring.set_password(KEYRING_SERVICE, KEYRING_USERNAME, token_str)
        return True, ""
    except Exception as e:
        errors.append(f"keyring: {e}")

    return False, "; ".join(errors) or "no keyring backend available"


def set_keyring_token(token_data: dict) -> bool:
    ok, _ = _write_keyring_token_with_reason(token_data)
    return ok


def delete_keyring_token() -> None:
    if shutil.which("secret-tool"):
        try:
            subprocess.run(
                ["secret-tool", "clear", "service", KEYRING_SERVICE, "username", KEYRING_USERNAME],
                capture_output=True,
                timeout=5,
            )
        except Exception:
            pass

    if sys.platform == "darwin" and shutil.which("security"):
        try:
            subprocess.run(
                ["security", "delete-generic-password", "-s", KEYRING_SERVICE, "-a", KEYRING_USERNAME],
                capture_output=True,
                timeout=5,
            )
        except Exception:
            pass

    _clear_secretstorage_items()

    try:
        import keyring
        keyring.delete_password(KEYRING_SERVICE, KEYRING_USERNAME)
    except Exception:
        pass


# ─── Synthesis Helpers ────────────────────────────────────────────────────────

def synthesize_ide_from_cli(email: str, cli: dict) -> dict:
    try:
        t = cli.get("token", {})
        expiry_str = t.get("expiry", "")
        try:
            dt = datetime.fromisoformat(expiry_str.split(".")[0] + "+00:00")
            exp_ms = int(dt.timestamp() * 1000)
        except Exception:
            exp_ms = 0

        return {
            "email": email,
            "credentials": {
                "access_token": t.get("access_token", ""),
                "token_type": t.get("token_type", "Bearer"),
                "refresh_token": t.get("refresh_token", ""),
                "id_token": cli.get("id_token", ""),
                "expiry_date": exp_ms,
            },
        }
    except Exception:
        return {}


def _build_cli_token_payload(token_src: dict, expiry_str: str = "") -> dict:
    payload = {
        "access_token": token_src.get("access_token", ""),
        "token_type": token_src.get("token_type", "Bearer"),
        "refresh_token": token_src.get("refresh_token", ""),
    }
    # Go's time.Time JSON unmarshaler rejects empty string ""; omit expiry unless populated.
    if expiry_str:
        payload["expiry"] = expiry_str
    return payload


def synthesize_cli_from_ide(ide: dict) -> dict:
    try:
        c = ide.get("credentials", {})
        email = ide.get("email", "")
        if not c and "token" in ide:
            t = ide.get("token", {})
            res = {
                "token": _build_cli_token_payload(t, t.get("expiry", "")),
                "auth_method": "consumer",
                "id_token": ide.get("id_token", ""),
            }
            if email or ide.get("id_token_email"):
                res["id_token_email"] = email or ide.get("id_token_email")
            return res
        exp_ms = c.get("expiry_date", 0)
        if exp_ms:
            dt = datetime.fromtimestamp(exp_ms / 1000.0, tz=timezone.utc)
            expiry_str = dt.isoformat()
        else:
            expiry_str = ""

        res = {
            "token": _build_cli_token_payload(c, expiry_str),
            "auth_method": "consumer",
            "id_token": c.get("id_token", ""),
        }
        if email:
            res["id_token_email"] = email
        return res
    except Exception:
        return {}


# ─── Core Account API ─────────────────────────────────────────────────────────

def _normalize_cli_format(email: str, cli_format: dict) -> dict:
    """Ensure CLI token payloads carry auth_method, id_token_email, and valid Go time expiry."""
    normalized = dict(cli_format)
    if isinstance(normalized.get("token"), dict) and normalized["token"].get("expiry") == "":
        tok = dict(normalized["token"])
        tok.pop("expiry", None)
        normalized["token"] = tok
    if not normalized.get("auth_method"):
        normalized["auth_method"] = "consumer"
    if email:
        normalized["id_token_email"] = email
    return normalized


def get_current_email() -> str:
    """Detect active email from Keyring, CLI token file, or IDE."""
    keyring_tok = get_keyring_token()
    if keyring_tok:
        email = get_cli_email(keyring_tok)
        if email:
            return email

    cli_cred = _read_first_json(_cli_read_paths())
    if cli_cred:
        email = get_cli_email(cli_cred)
        if email:
            return email

    ide_cred = _read_first_json(_ide_read_paths())
    if ide_cred:
        email = get_ide_email(ide_cred)
        if email:
            return email

    return ""


def get_current_account() -> Optional[str]:
    email = get_current_email()
    return email if email else None


def get_saved_accounts() -> List[str]:
    tokens = load_saved_tokens()
    return list(tokens.keys())


def set_active_email(email: str) -> None:
    tokens = load_saved_tokens()
    if email not in tokens:
        raise ValueError(f"Account '{email}' not found.")

    acct = tokens[email]
    cli_format = acct.get("cli_format")
    if not cli_format or not isinstance(cli_format, dict):
        cli_format = synthesize_cli_from_ide(acct.get("ide_format") or acct)

    if isinstance(cli_format, dict) and cli_format:
        cli_format = _normalize_cli_format(email, cli_format)

    ide_format = acct.get("ide_format")
    if not ide_format or not isinstance(ide_format, dict) or "credentials" not in ide_format:
        ide_format = synthesize_ide_from_cli(email, cli_format)

    if isinstance(ide_format, dict) and ide_format:
        ide_format = dict(ide_format)
        ide_format["email"] = email

    existing_keyring, read_err = _read_keyring_token_with_reason()
    if cli_format:
        keyring_ok, write_err = _write_keyring_token_with_reason(cli_format)
        write_json_file(CLI_CRED_FILE, cli_format)
        # Fail loudly if an active keyring backend exists (or already holds a token) and update failed,
        # otherwise agy CLI would silently continue using the previous keyring account.
        if not keyring_ok and (existing_keyring is not None or not read_err):
            raise RuntimeError(f"Failed to update system keyring: {write_err}")

    if ide_format:
        write_json_file(IDE_CRED_FILE, ide_format)

    clear_ide_cache()


def switch_account(email: str) -> Tuple[bool, str]:
    try:
        set_active_email(email)
        return True, f"Switched to {email}"
    except Exception as e:
        return False, str(e)


def save_current_account() -> Tuple[bool, str]:
    """Capture active login from Keyring, CLI, or IDE and store in oauth_tokens.json."""
    tokens = load_saved_tokens()
    keyring_cred, keyring_err = _read_keyring_token_with_reason()
    cli_cred = _read_first_json(_cli_read_paths())
    ide_cred = _read_first_json(_ide_read_paths())

    keyring_email = get_cli_email(keyring_cred)
    cli_email = get_cli_email(cli_cred)
    ide_email = get_ide_email(ide_cred)

    saved_any = False
    source_cli = keyring_cred if keyring_email else cli_cred
    source_email = keyring_email or cli_email

    if source_email and source_cli:
        if source_email not in tokens:
            tokens[source_email] = {}
        normalized_cli = _normalize_cli_format(source_email, source_cli)
        tokens[source_email]["email"] = source_email
        tokens[source_email]["cli_format"] = normalized_cli
        ide_syn = synthesize_ide_from_cli(source_email, normalized_cli)
        tokens[source_email]["ide_format"] = ide_syn
        tokens[source_email]["credentials"] = ide_syn.get("credentials", {})
        saved_any = True

    if ide_email and ide_cred:
        if ide_email not in tokens:
            tokens[ide_email] = {}
        tokens[ide_email]["email"] = ide_email
        tokens[ide_email]["credentials"] = ide_cred.get("credentials", {})
        tokens[ide_email]["ide_format"] = ide_cred
        if not tokens[ide_email].get("cli_format"):
            tokens[ide_email]["cli_format"] = synthesize_cli_from_ide(ide_cred)
        if isinstance(tokens[ide_email].get("cli_format"), dict) and tokens[ide_email]["cli_format"]:
            tokens[ide_email]["cli_format"] = _normalize_cli_format(ide_email, tokens[ide_email]["cli_format"])
        saved_any = True

    if saved_any:
        save_tokens(tokens)
        emails = list(set(filter(None, [keyring_email, cli_email, ide_email])))
        return True, f"Saved account(s): {', '.join(sorted(emails))}"
    if keyring_err:
        return (
            False,
            f"Could not detect active account (Keyring check failed: {keyring_err}). "
            "Unlock your OS keyring or paste token JSON manually via [2].",
        )
    return False, "No active accounts found in Keyring, CLI, or IDE. Please log in first."


def add_account_from_raw_token(token_str: str) -> Tuple[bool, str]:
    """Allow adding an account by pasting raw CLI, IDE, or oauth_tokens entry JSON."""
    try:
        data = json.loads(token_str.strip())
        if not isinstance(data, dict):
            return False, "Token payload must be a JSON object."

        # Unwrap stored oauth_tokens.json entry format if pasted directly
        raw_cli = data.get("cli_format") if isinstance(data.get("cli_format"), dict) else None
        raw_ide = data.get("ide_format") if isinstance(data.get("ide_format"), dict) else None

        email = (
            get_cli_email(data)
            or get_ide_email(data)
            or (get_cli_email(raw_cli) if raw_cli else "")
            or (get_ide_email(raw_ide) if raw_ide else "")
            or data.get("email", "")
        )
        if not email:
            return False, "Could not extract email from token JSON (missing email / id_token_email / id_token)."

        if raw_cli or raw_ide:
            ide_format = raw_ide if raw_ide else synthesize_ide_from_cli(email, raw_cli or {})
            cli_format = _normalize_cli_format(email, raw_cli if raw_cli else synthesize_cli_from_ide(ide_format))
        elif "token" in data:
            cli_format = _normalize_cli_format(email, data)
            ide_format = synthesize_ide_from_cli(email, cli_format)
        elif "credentials" in data:
            ide_format = dict(data)
            ide_format["email"] = email
            cli_format = _normalize_cli_format(email, synthesize_cli_from_ide(ide_format))
        else:
            return False, "Unrecognized token JSON structure (expected 'token' or 'credentials' object)."

        tokens = load_saved_tokens()
        existing_limit = tokens.get(email, {}).get("last_limit") if isinstance(tokens.get(email), dict) else None
        entry = {
            "email": email,
            "credentials": ide_format.get("credentials", {}) if isinstance(ide_format, dict) else {},
            "ide_format": ide_format,
            "cli_format": cli_format,
        }
        if existing_limit is not None:
            entry["last_limit"] = existing_limit
        tokens[email] = entry
        save_tokens(tokens)
        return True, f"Account {email} added successfully."
    except Exception as e:
        return False, f"Invalid JSON format: {e}"


def delete_account(email: str) -> Tuple[bool, str]:
    tokens = load_saved_tokens()
    if email not in tokens:
        return False, f"Account '{email}' not found."

    del tokens[email]
    save_tokens(tokens)

    current_email = get_current_email()
    if current_email == email:
        if tokens:
            next_email = list(tokens.keys())[0]
            try:
                set_active_email(next_email)
                return True, f"Deleted {email}. Switched active to {next_email}."
            except Exception:
                pass
        else:
            delete_keyring_token()
            if os.path.exists(CLI_CRED_FILE):
                try: os.remove(CLI_CRED_FILE)
                except Exception: pass
            if os.path.exists(IDE_CRED_FILE):
                try: os.remove(IDE_CRED_FILE)
                except Exception: pass
            clear_ide_cache()
            return True, f"Deleted {email}. No accounts remaining."

    return True, f"Deleted account: {email}"


def rotate_account() -> Tuple[bool, str]:
    tokens = load_saved_tokens()
    if not tokens:
        return False, "No accounts saved."

    emails = list(tokens.keys())
    current_email = get_current_email()

    try:
        idx = emails.index(current_email)
        next_idx = (idx + 1) % len(emails)
    except ValueError:
        next_idx = 0

    next_email = emails[next_idx]
    ok, msg = switch_account(next_email)
    if ok:
        return True, next_email
    return False, msg


# ─── Status & Limits ──────────────────────────────────────────────────────────

BOLD    = "\033[1m"
DIM     = "\033[2m"
RESET   = "\033[0m"
GREEN   = "\033[32m"
YELLOW  = "\033[33m"
RED     = "\033[31m"
CYAN    = "\033[36m"
WHITE   = "\033[97m"

def _pct_color(pct: float) -> str:
    if pct >= 60: return GREEN
    elif pct >= 25: return YELLOW
    return RED

def _parse_refresh_timestamp(ts_str: str) -> Optional[datetime]:
    s = ts_str.strip()
    if not s:
        return None
    if s.endswith("Z"):
        s = s[:-1] + "+00:00"
    # Normalize space-separated short offsets like '2026-12-03 14:11 +05' -> '2026-12-03 14:11+05:00'
    m = re.match(r"^(\d{4}-\d{2}-\d{2}[T ]\d{2}:\d{2}(?::\d{2})?)\s*([+-]\d{2})(?::?(\d{2}))?$", s)
    if m:
        hhmm = m.group(3) or "00"
        s = f"{m.group(1)}{m.group(2)}:{hhmm}"
    try:
        dt = datetime.fromisoformat(s)
        if dt.tzinfo is None:
            dt = dt.replace(tzinfo=timezone.utc)
        return dt
    except Exception:
        return None


def _format_refresh(iso_ts: str) -> str:
    dt = _parse_refresh_timestamp(iso_ts)
    if dt is None:
        return ""
    now = datetime.now(timezone.utc)
    diff = dt - now
    if diff.total_seconds() <= 0:
        return "refreshes soon"
    total_min = int(diff.total_seconds() / 60)
    h, m = divmod(total_min, 60)
    return f"Refreshes in {h}h {m}m" if h > 0 else f"Refreshes in {m}m"


def _compact_refresh(refresh: str) -> str:
    if not refresh:
        return "-"
    if "soon" in refresh.lower():
        return "soon"
    m_h = re.search(r"(\d+h)", refresh)
    if m_h:
        return m_h.group(1)
    m_m = re.search(r"(\d+m)", refresh)
    if m_m:
        return m_m.group(1)
    return "-"


def _parse_usage_output(output: str) -> Dict[str, List[dict]]:
    """Parse `agy -p /usage` output in either TSV or space-aligned table format."""
    groups: Dict[str, List[dict]] = {}
    for raw_line in output.strip().splitlines():
        line = raw_line.strip()
        if not line or line.lower().startswith("quota:"):
            continue
        if "\t" in line:
            parts = [p.strip() for p in line.split("\t")]
        else:
            parts = [p.strip() for p in re.split(r"\s{2,}", line)]
        if len(parts) < 3:
            continue
        group, ltype, pct_str = parts[0], parts[1], parts[2].replace("%", "").strip()
        ts_str = parts[3] if len(parts) > 3 else ""
        try:
            pct = float(pct_str)
        except ValueError:
            continue
        groups.setdefault(group, []).append({
            "type": ltype,
            "pct": pct,
            "refresh": _format_refresh(ts_str),
        })
    return groups


_parse_usage_tsv = _parse_usage_output

_AUTH_PROMPT_MARKERS = (
    "accounts.google.com",
    "authentication required",
    "you are not logged into antigravity",
    "invalid_grant",
)


def _find_agy_binary() -> Optional[str]:
    """Locate the `agy` executable across PATH and standard user install locations."""
    found = shutil.which("agy")
    if found:
        return found
    names = ["agy.exe", "agy.cmd", "agy"] if sys.platform == "win32" else ["agy"]
    candidates = [
        os.path.expanduser("~/.local/bin"),
        os.path.expanduser("~/.gemini/antigravity-cli/bin"),
        "/usr/local/bin",
        "/opt/homebrew/bin",
    ]
    for directory in candidates:
        for name in names:
            path = os.path.join(directory, name)
            if os.path.isfile(path) and os.access(path, os.X_OK):
                return path
    return None


def _run_agy_usage(agy_bin: str, timeout: int = 25) -> Tuple[int, str, str, bool]:
    """Run `agy -p /usage`, terminating promptly if interactive OAuth login is triggered."""
    env = os.environ.copy()
    if sys.platform != "win32":
        env["BROWSER"] = "/bin/false"
    env.pop("DISPLAY", None)
    env.pop("WAYLAND_DISPLAY", None)

    proc = subprocess.Popen(
        [agy_bin, "-p", "/usage"],
        stdin=subprocess.DEVNULL,
        stdout=subprocess.PIPE,
        stderr=subprocess.PIPE,
        text=True,
        encoding="utf-8",
        errors="replace",
        env=env,
    )

    out_chunks: List[str] = []
    err_chunks: List[str] = []
    auth_event = threading.Event()

    def _drain(stream, target: List[str]) -> None:
        if stream is None:
            return
        try:
            for line in iter(stream.readline, ""):
                target.append(line)
                low = line.lower()
                if any(marker in low for marker in _AUTH_PROMPT_MARKERS):
                    auth_event.set()
        except Exception:
            pass
        finally:
            try:
                stream.close()
            except Exception:
                pass

    t_out = threading.Thread(target=_drain, args=(proc.stdout, out_chunks), daemon=True)
    t_err = threading.Thread(target=_drain, args=(proc.stderr, err_chunks), daemon=True)
    t_out.start()
    t_err.start()

    deadline = time.monotonic() + timeout
    while proc.poll() is None:
        if auth_event.is_set():
            proc.terminate()
            try:
                proc.wait(timeout=2)
            except subprocess.TimeoutExpired:
                proc.kill()
                proc.wait(timeout=2)
            t_out.join(timeout=1)
            t_err.join(timeout=1)
            return proc.returncode or 1, "".join(out_chunks), "".join(err_chunks), True
        if time.monotonic() >= deadline:
            proc.kill()
            proc.wait(timeout=2)
            t_out.join(timeout=1)
            t_err.join(timeout=1)
            raise subprocess.TimeoutExpired(cmd=[agy_bin, "-p", "/usage"], timeout=timeout)
        time.sleep(0.05)

    t_out.join(timeout=1)
    t_err.join(timeout=1)
    return proc.returncode or 0, "".join(out_chunks), "".join(err_chunks), auth_event.is_set()


def _first_detail_line(text: str, limit: int = 80) -> str:
    for line in text.splitlines():
        stripped = line.strip()
        if stripped:
            return stripped[: limit - 3] + "..." if len(stripped) > limit else stripped
    return ""


def _restore_account_state(
    orig_keyring: Optional[dict],
    orig_cli: Optional[dict],
    orig_ide: Optional[dict],
) -> None:
    if orig_keyring:
        set_keyring_token(orig_keyring)
    else:
        delete_keyring_token()

    if orig_ide:
        write_json_file(IDE_CRED_FILE, orig_ide)
    elif os.path.exists(IDE_CRED_FILE):
        try:
            os.remove(IDE_CRED_FILE)
        except Exception:
            pass

    if orig_cli:
        write_json_file(CLI_CRED_FILE, orig_cli)
    elif os.path.exists(CLI_CRED_FILE):
        try:
            os.remove(CLI_CRED_FILE)
        except Exception:
            pass

    clear_ide_cache()


COOLDOWN_SECONDS = 300  # 5-minute cooldown after an account hits 429 quota exhaustion


def _canonical_group_key(group_name: str) -> str:
    low = group_name.lower()
    if "gemini" in low:
        return "gemini"
    if "claude" in low or "gpt" in low:
        return "claude"
    return re.sub(r"[^a-z0-9]+", "_", low).strip("_") or "other"


def _extract_quota_metrics(groups: Dict[str, List[dict]]) -> Tuple[float, Dict[str, float]]:
    """Compute overall score and per-group effective (min remaining %) quotas."""
    group_limits: Dict[str, float] = {}
    for group_name, limits in groups.items():
        pcts = [float(lim["pct"]) for lim in limits if "pct" in lim]
        if not pcts:
            continue
        key = _canonical_group_key(group_name)
        eff = min(pcts)
        group_limits[key] = min(group_limits[key], eff) if key in group_limits else eff

    if not group_limits:
        return 0.0, {}
    overall = round(sum(group_limits.values()) / len(group_limits), 1)
    return overall, group_limits


def _format_quota_summary(group_limits: Dict[str, float]) -> str:
    parts = []
    if "gemini" in group_limits:
        parts.append(f"Gemini {group_limits['gemini']:.0f}%")
    if "claude" in group_limits:
        parts.append(f"Claude/GPT {group_limits['claude']:.0f}%")
    for key, val in group_limits.items():
        if key not in ("gemini", "claude"):
            parts.append(f"{key} {val:.0f}%")
    return ", ".join(parts)


def print_account_status() -> None:
    tokens = load_saved_tokens()
    if not tokens:
        print("No accounts saved.")
        return

    agy_bin = _find_agy_binary()
    if not agy_bin:
        print(f"{RED}❌  'agy' CLI not found in PATH. Install Antigravity CLI to check limits.{RESET}")
        return

    orig_keyring = get_keyring_token()
    orig_cli = _read_first_json(_cli_read_paths())
    orig_ide = _read_first_json(_ide_read_paths())
    orig_email = get_current_email()

    W = 60
    print(f"\n{BOLD}{CYAN}{'═' * W}{RESET}")
    print(f"{BOLD}{CYAN}  🤖  ANTIGRAVITY ACCOUNTS & RATE LIMITS{RESET}")
    print(f"{BOLD}{CYAN}{'═' * W}{RESET}")

    try:
        for email in list(tokens.keys()):
            is_active = (email == orig_email)
            badge = f"{GREEN}● ACTIVE{RESET}" if is_active else f"{DIM}○ saved {RESET}"

            print(f"\n  {BOLD}{WHITE}{email}{RESET}  {badge}")
            print(f"  {DIM}{'─' * (W - 2)}{RESET}")
            print(f"  {DIM}Fetching limits...{RESET}", end="\r")
            sys.stdout.flush()

            try:
                set_active_email(email)
            except Exception as e:
                print(" " * 40, end="\r")
                print(f"  {RED}❌  Could not activate account: {e}{RESET}")
                continue

            try:
                rc, stdout, stderr, auth_failed = _run_agy_usage(agy_bin, timeout=25)
            except subprocess.TimeoutExpired:
                print(" " * 40, end="\r")
                print(f"  {RED}❌  Timeout (Waiting for response){RESET}")
                tokens[email]["last_limit"] = -1
                continue
            except OSError as e:
                print(" " * 40, end="\r")
                print(f"  {RED}❌  Failed to invoke 'agy': {e}{RESET}")
                tokens[email]["last_limit"] = -1
                continue

            print(" " * 40, end="\r")
            groups = _parse_usage_output(stdout) if stdout.strip() else {}
            if not groups:
                combined = f"{stderr}\n{stdout}".lower()
                if auth_failed or any(m in combined for m in (*_AUTH_PROMPT_MARKERS, "login", "authorization")):
                    print(f"  {RED}❌  Token expired (Login required){RESET}")
                else:
                    detail = _first_detail_line(stderr) or _first_detail_line(stdout)
                    suffix = f" ({detail})" if detail else ""
                    print(f"  {RED}❌  Could not fetch limits{suffix}{RESET}")
                tokens[email]["last_limit"] = -1
                continue

            overall_limit, group_limits = _extract_quota_metrics(groups)
            for group_name, limits in groups.items():
                upper_g = group_name.upper()
                g_name = "Gemini" if "GEMINI" in upper_g else "Claude/GPT" if "CLAUDE" in upper_g else group_name[:10]
                lim_strs = []
                for lim in limits:
                    pct, ltype, refresh = lim["pct"], lim["type"], lim["refresh"]
                    ref = _compact_refresh(refresh)
                    label = "W" if "Weekly" in ltype else "5H" if "Five" in ltype else "L"

                    filled = round(pct / 100 * 10)
                    bar = "█" * filled + "░" * (10 - filled)
                    c_bar = f"{DIM}[{RESET}{_pct_color(pct)}{bar}{RESET}{DIM}]{RESET}"
                    lim_strs.append(f"{DIM}{label}:{RESET} {c_bar} {_pct_color(pct)}{pct:>3.0f}%{RESET} {DIM}({ref}){RESET}")

                print(f"    {BOLD}{g_name:<10}{RESET} " + f" {DIM}│{RESET} ".join(lim_strs))

            tokens[email]["last_limit"] = overall_limit
            tokens[email]["group_limits"] = group_limits
            if overall_limit > 0:
                tokens[email].pop("exhausted_at", None)

        # Sort & persist
        sorted_emails = sorted(tokens.keys(), key=lambda e: tokens[e].get("last_limit", -1), reverse=True)
        sorted_tokens = {e: tokens[e] for e in sorted_emails}
        save_tokens(sorted_tokens)
    except KeyboardInterrupt:
        print(f"\n  {YELLOW}⚠️  Cancelled. Restoring active account...{RESET}")
    finally:
        _restore_account_state(orig_keyring, orig_cli, orig_ide)

    print(f"\n{BOLD}{CYAN}{'═' * W}{RESET}\n")


def _candidate_priority(data: dict, model_group: str, now: float) -> Tuple[int, int, float]:
    exhausted_at = float(data.get("exhausted_at", 0) or 0)
    cooled_down = 1 if (now - exhausted_at) >= COOLDOWN_SECONDS else 0
    raw_gl = data.get("group_limits")
    group_limits: dict = raw_gl if isinstance(raw_gl, dict) else {}
    if model_group and model_group in group_limits:
        score = float(group_limits[model_group])
    else:
        score = float(data.get("last_limit", 100.0))
    usable_hint = 1 if score > 0 else 0
    return (cooled_down, usable_hint, score)


def auto_switch_account(
    model_group: str = "",
    verify_quota: bool = True,
    exhausted_email: Optional[str] = None,
) -> Tuple[bool, str]:
    """Switch to another saved account with available quota, avoiding exhausted loops."""
    tokens = load_saved_tokens()
    if not tokens:
        return False, "No saved accounts available."

    current = exhausted_email or get_current_email()
    now = time.time()

    if current and current in tokens:
        tokens[current]["exhausted_at"] = now
        if model_group:
            gl = tokens[current].setdefault("group_limits", {})
            if isinstance(gl, dict):
                gl[model_group] = 0.0
                if all(v <= 0 for v in gl.values()):
                    tokens[current]["last_limit"] = 0.0
        else:
            tokens[current]["last_limit"] = 0.0
        save_tokens(tokens)

    candidates = [em for em in tokens.keys() if em != current]
    if not candidates:
        return False, "No other saved accounts available to switch to."

    candidates.sort(key=lambda em: _candidate_priority(tokens[em], model_group, now), reverse=True)
    non_cooldown = [em for em in candidates if (now - float(tokens[em].get("exhausted_at", 0) or 0)) >= COOLDOWN_SECONDS]
    ordered = non_cooldown if non_cooldown else candidates

    agy_bin = _find_agy_binary() if verify_quota else None
    if not agy_bin:
        for em in ordered:
            _, usable_hint, _ = _candidate_priority(tokens[em], model_group, now)
            if usable_hint:
                ok, msg = switch_account(em)
                if ok:
                    return True, f"Auto-switched to {em}"
                return False, msg
        return False, "All other saved accounts are exhausted."

    orig_keyring = get_keyring_token()
    orig_cli = _read_first_json(_cli_read_paths())
    orig_ide = _read_first_json(_ide_read_paths())

    switched = False
    try:
        for cand in ordered:
            try:
                set_active_email(cand)
            except Exception:
                continue

            try:
                _rc, stdout, stderr, auth_failed = _run_agy_usage(agy_bin, timeout=15)
            except (subprocess.TimeoutExpired, OSError):
                continue

            groups = _parse_usage_output(stdout) if stdout.strip() else {}
            if not groups:
                combined = f"{stderr}\n{stdout}".lower()
                if auth_failed or any(m in combined for m in (*_AUTH_PROMPT_MARKERS, "login", "authorization")):
                    tokens[cand]["last_limit"] = -1
                    tokens[cand]["exhausted_at"] = time.time()
                continue

            overall_limit, group_limits = _extract_quota_metrics(groups)
            tokens[cand]["last_limit"] = overall_limit
            tokens[cand]["group_limits"] = group_limits

            target_pct = (
                group_limits[model_group]
                if model_group and model_group in group_limits
                else (max(group_limits.values()) if group_limits else overall_limit)
            )
            if target_pct > 0:
                tokens[cand].pop("exhausted_at", None)
                save_tokens(tokens)
                switched = True
                summary = _format_quota_summary(group_limits)
                detail = f" ({summary})" if summary else ""
                return True, f"Auto-switched to {cand}{detail}"

            tokens[cand]["exhausted_at"] = time.time()

        save_tokens(tokens)
        return False, "All other saved accounts have exhausted limits or expired tokens."
    finally:
        if not switched:
            _restore_account_state(orig_keyring, orig_cli, orig_ide)


# ─── CLI Entrypoint for agy-oauth-manager compatibility ───────────────────────

def cli_main() -> None:
    parser = argparse.ArgumentParser(description="Antigravity Account & OAuth Manager")
    group = parser.add_mutually_exclusive_group(required=True)
    group.add_argument("--save", action="store_true", help="Save active account")
    group.add_argument("--rotate", action="store_true", help="Rotate to next account")
    group.add_argument("--current", action="store_true", help="Show current account")
    group.add_argument("--status", action="store_true", help="Check limits across accounts")
    group.add_argument("--switch", type=str, metavar="EMAIL", help="Switch to account")
    group.add_argument("--delete", type=str, metavar="EMAIL", help="Delete account")
    group.add_argument("--auto-switch", action="store_true", help="Auto switch to an account with quota")
    args = parser.parse_args()

    if args.save:
        ok, msg = save_current_account()
        print(f"✅ {msg}" if ok else f"❌ {msg}", file=sys.stdout if ok else sys.stderr)
        sys.exit(0 if ok else 1)
    elif args.rotate:
        ok, msg = rotate_account()
        if ok:
            print(f"ECHO_EMAIL:{msg}")
            sys.exit(0)
        else:
            print(msg, file=sys.stderr)
            sys.exit(1)
    elif args.current:
        email = get_current_email()
        if email:
            print(f"ECHO_EMAIL:{email}")
        else:
            print("No active account.", file=sys.stderr)
            sys.exit(1)
    elif args.status:
        print_account_status()
    elif args.switch:
        ok, msg = switch_account(args.switch)
        print(f"✅ {msg}" if ok else f"❌ {msg}", file=sys.stdout if ok else sys.stderr)
        sys.exit(0 if ok else 1)
    elif args.delete:
        ok, msg = delete_account(args.delete)
        print(f"✅ {msg}" if ok else f"❌ {msg}", file=sys.stdout if ok else sys.stderr)
        sys.exit(0 if ok else 1)
    elif args.auto_switch:
        ok, msg = auto_switch_account()
        if ok:
            print(msg)
            sys.exit(0)
        else:
            print(msg, file=sys.stderr)
            sys.exit(1)


if __name__ == "__main__":
    cli_main()
