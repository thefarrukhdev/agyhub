import json
import re
import shutil
import os
from datetime import datetime, timedelta
from functools import lru_cache
from pathlib import Path
from typing import List, Dict, Optional, Tuple

from agyhub.core.config import BRAIN_DIR
from agyhub.core.plain_text import clean_text, strip_markdown
from agyhub.i18n.manager import _t

def get_relative_time(mtime: float) -> str:
    """Convert a timestamp into a human-readable relative time format."""
    diff = datetime.now() - datetime.fromtimestamp(mtime)
    if diff < timedelta(minutes=1):
        return _t('just_now')
    if diff < timedelta(hours=1):
        return _t('min_ago', n=diff.seconds // 60)
    if diff < timedelta(days=1):
        hours = diff.seconds // 3600
        return _t('hr_ago' if hours == 1 else 'hrs_ago', n=hours)
    if diff < timedelta(days=2):
        return _t('yesterday')
    return _t('days_ago', n=diff.days)

def extract_user_prompt(log_file: Path) -> str:
    """Safely and efficiently extract the first meaningful user prompt from a session log file."""
    try:
        with open(log_file, 'r', encoding='utf-8') as f:
            for line in f:
                if '"USER_INPUT"' not in line:
                    continue
                
                try:
                    data = json.loads(line)
                    if data.get('type') == 'USER_INPUT':
                        content = data.get('content', '')
                        
                        if isinstance(content, dict):
                            content_str = content.get('text', '')
                        elif isinstance(content, list):
                            content_str = ' '.join(str(c) for c in content)
                        else:
                            content_str = str(content)
                        
                        match = re.search(r'<USER_REQUEST>\s*(.*?)\s*</USER_REQUEST>', content_str, re.DOTALL)
                        prompt_text = match.group(1).strip() if match else content_str.strip()

                        prompt_text = re.sub(r'<[^>]+>', '', prompt_text)
                        clean_prompt = ' '.join(prompt_text.split())
                        
                        if clean_prompt:
                            return clean_prompt
                except json.JSONDecodeError:
                    continue
    except Exception:
        pass
    return _t('prompt_no_prompt')

# The preview needs only the end of a transcript, and they grow to many megabytes
_PREVIEW_TAIL_BYTES = 512 * 1024
_PREVIEW_MESSAGES = 12
_PREVIEW_CHARS = 1200


def _typed_text(content: str) -> str:
    """The user's own words, without the metadata Antigravity adds around them."""
    match = re.search(r'<USER_REQUEST>(.*?)</USER_REQUEST>', content, re.DOTALL)
    return clean_text(match.group(1) if match else content)


@lru_cache(maxsize=64)
def _parse_preview(log_file: Path, _mtime_ns: int) -> Tuple[Tuple[str, str], ...]:
    with open(log_file, 'rb') as f:
        size = f.seek(0, os.SEEK_END)
        f.seek(max(0, size - _PREVIEW_TAIL_BYTES))
        lines = f.read().decode('utf-8', errors='replace').split('\n')

    messages: List[Tuple[str, str]] = []
    for line in lines:
        try:
            entry = json.loads(line)
        except (ValueError, RecursionError):
            continue  # the first line is usually cut in half
        if not isinstance(entry, dict) or not isinstance(entry.get('content'), str):
            continue
        if entry.get('type') == 'USER_INPUT':
            role, text = 'user', _typed_text(entry['content'])
        elif entry.get('type') == 'PLANNER_RESPONSE':
            role, text = 'assistant', clean_text(strip_markdown(entry['content']))
        else:
            continue
        if text:
            # Of the notes written while working, only the last one is the answer
            if role == 'assistant' and messages and messages[-1][0] == role:
                messages.pop()
            messages.append((role, text[:_PREVIEW_CHARS]))
    return tuple(messages[-_PREVIEW_MESSAGES:])


def read_preview(session_path: Path) -> Tuple[Tuple[str, str], ...]:
    """The latest (role, text) messages of a session, oldest first."""
    log_file = session_path / '.system_generated' / 'logs' / 'transcript.jsonl'
    try:
        return _parse_preview(log_file, log_file.stat().st_mtime_ns)
    except OSError:
        return ()


def get_sessions(search_query: str = "") -> List[Dict]:
    """Fetch sessions from the SQLite cache (fast startup sync + DB query)."""
    from agyhub.core.db import sync_cache, query_sessions  # late import avoids circular

    # Run the lightweight filesystem sync on every call so that mutations
    # (delete, tag, pin) made outside this process are always reflected.
    sync_cache()

    cached = query_sessions(search_query=search_query)

    sessions = []
    for row in cached:
        sid = row['id']
        conv_dir = BRAIN_DIR / sid
        sessions.append({
            'id':       sid,
            'mtime':    row['mtime'],
            'relative': get_relative_time(row['mtime']),
            'prompt':   row['prompt'],
            'path':     conv_dir,
            'pinned':   row['pinned'],
            'tag':      row['tag'],
        })

    return sessions

def safe_delete_session(path: Path):
    """Delete a session, handling symlinks correctly."""
    if path.is_symlink():
        path.unlink()
    else:
        shutil.rmtree(path)

def toggle_pin_file(session_path: Path, pin: bool):
    pin_file = session_path / '.agy_pinned'
    if pin:
        pin_file.touch()
    else:
        if pin_file.exists():
            pin_file.unlink()

def write_tag_file(session_path: Path, tag: str):
    tag_file = session_path / '.agy_tag'
    if tag:
        tag_file.write_text(tag, encoding='utf-8')
    else:
        if tag_file.exists():
            tag_file.unlink()

def resolve_session_selection(select_str: str, sessions: List[Dict]) -> Optional[Dict]:
    """Resolve a user input string (index or ID) to a session."""
    for s in sessions:
        if s['id'] == select_str:
            return s
            
    if select_str.isdigit():
        idx = int(select_str) - 1
        if 0 <= idx < len(sessions):
            return sessions[idx]
            
    for s in sessions:
        if s['id'].startswith(select_str):
            return s
            
    return None


_EXECUTOR_QUOTA_RE = re.compile(
    r"(?:agent executor error|generating and executing).*?(?:ResourceExhausted|RESOURCE_EXHAUSTED|QUOTA_EXHAUSTED|HTTP 429|code 429|Individual quota reached|exhausted your quota)"
    r"|You have exhausted your quota on this model",
    re.IGNORECASE,
)
_LOG_EMAIL_RE = re.compile(r"applyAuthResult:\s*email=([^,\s]+)")
_LOG_MODEL_RE = re.compile(r'Propagating selected model override to backend:\s*label="([^"]+)"')
_LOG_CONV_RE = re.compile(
    r"(?:Resuming conversation|Forwarding user message to conversation|Streaming conversation)\s+([0-9a-f]{8}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{12})",
    re.IGNORECASE,
)


def _infer_model_group(label: str) -> str:
    low = label.lower()
    if "claude" in low or "gpt" in low:
        return "claude"
    if "gemini" in low:
        return "gemini"
    return ""


def _terminate_agy_gracefully(proc) -> None:
    import signal
    import subprocess
    if proc.poll() is not None:
        return
    try:
        if os.name == "posix":
            proc.send_signal(signal.SIGINT)
        else:
            proc.terminate()
        proc.wait(timeout=3)
    except subprocess.TimeoutExpired:
        proc.terminate()
        try:
            proc.wait(timeout=2)
        except subprocess.TimeoutExpired:
            proc.kill()
            proc.wait(timeout=2)
    except Exception:
        pass


def _watch_agy_log(
    log_path: str,
    proc,
    stop_event,
    state: Dict[str, str],
) -> None:
    """Monitor per-session agy log for hard 429 quota exhaustion and auto-switch accounts."""
    import time
    from agyhub.core.accounts import auto_switch_account

    offset = 0
    last_attempt_at = 0.0

    while not stop_event.is_set() and proc.poll() is None:
        try:
            if os.path.exists(log_path):
                with open(log_path, "r", encoding="utf-8", errors="replace") as f:
                    f.seek(offset)
                    chunk = f.read()
                    offset = f.tell()
                if chunk:
                    quota_hit = False
                    for line in chunk.splitlines():
                        m_email = _LOG_EMAIL_RE.search(line)
                        if m_email:
                            state["email"] = m_email.group(1)
                        m_model = _LOG_MODEL_RE.search(line)
                        if m_model:
                            grp = _infer_model_group(m_model.group(1))
                            if grp:
                                state["model_group"] = grp
                        m_conv = _LOG_CONV_RE.search(line)
                        if m_conv:
                            state["conv_id"] = m_conv.group(1)
                        if _EXECUTOR_QUOTA_RE.search(line):
                            quota_hit = True

                    if quota_hit and (time.monotonic() - last_attempt_at) > 15.0:
                        last_attempt_at = time.monotonic()
                        time.sleep(0.25)
                        ok, msg = auto_switch_account(
                            model_group=state.get("model_group", ""),
                            verify_quota=True,
                            exhausted_email=state.get("email") or None,
                        )
                        if ok:
                            state["switched_msg"] = msg
                            _terminate_agy_gracefully(proc)
                            return
        except Exception:
            pass
        stop_event.wait(0.25)


def _run_agy_with_retry(cmd: List[str], auto_switch: bool = True) -> None:
    import subprocess
    import sys
    import tempfile
    import threading
    import time
    from agyhub.core.accounts import _find_agy_binary, auto_switch_account, get_saved_accounts
    from agyhub.ui.colors import Colors

    try:
        import termios
    except ImportError:
        termios = None  # type: ignore[assignment]

    agy_bin = _find_agy_binary() or cmd[0]
    current_cmd = [agy_bin] + cmd[1:]

    while True:
        saved_tty = None
        stdin_fd = None
        if termios is not None and sys.stdin.isatty():
            try:
                stdin_fd = sys.stdin.fileno()
                saved_tty = termios.tcgetattr(stdin_fd)
            except Exception:
                saved_tty = None

        log_path = ""
        stop_event = threading.Event()
        watcher: Optional[threading.Thread] = None
        watch_state: Dict[str, str] = {}

        if "--conversation" in current_cmd:
            try:
                idx = current_cmd.index("--conversation")
                if idx + 1 < len(current_cmd):
                    watch_state["conv_id"] = current_cmd[idx + 1]
            except ValueError:
                pass

        try:
            if auto_switch:
                tf = tempfile.NamedTemporaryFile(prefix="agyhub_agy_", suffix=".log", delete=False)
                log_path = tf.name
                tf.close()
                launch_cmd = [current_cmd[0], "--log-file", log_path] + current_cmd[1:]
            else:
                launch_cmd = list(current_cmd)

            proc = subprocess.Popen(launch_cmd)
            if auto_switch and len(get_saved_accounts()) >= 2:
                watcher = threading.Thread(
                    target=_watch_agy_log,
                    args=(log_path, proc, stop_event, watch_state),
                    daemon=True,
                )
                watcher.start()

            rc = proc.wait()
        finally:
            stop_event.set()
            if watcher is not None:
                watcher.join(timeout=1.5)
            if log_path and os.path.exists(log_path):
                try:
                    os.unlink(log_path)
                except Exception:
                    pass
            if termios is not None and saved_tty is not None and stdin_fd is not None:
                try:
                    termios.tcsetattr(stdin_fd, termios.TCSADRAIN, saved_tty)
                except Exception:
                    pass

        switched_msg = watch_state.get("switched_msg")
        if switched_msg:
            if sys.stdout.isatty():
                sys.stdout.write("\033[?1049l\033[?25h\033[0m\n")
                sys.stdout.flush()
            email_note = f" on {watch_state['email']}" if watch_state.get("email") else ""
            print(f"\n{Colors.YELLOW}⚡ Quota exhausted{email_note}.{Colors.RESET}")
            print(f"{Colors.GREEN}✨ {switched_msg}{Colors.RESET}")
            print(f"{Colors.CYAN}🔄 Resuming conversation automatically...{Colors.RESET}\n")
            conv_id = watch_state.get("conv_id")
            if conv_id:
                current_cmd = [agy_bin, "--conversation", conv_id]
            time.sleep(0.8)
            continue

        if rc == 0:
            break

        if not auto_switch or len(get_saved_accounts()) < 2:
            break

        print(f"\n{Colors.DIM}Session ended with an error (exit {rc}).{Colors.RESET}")
        print(f"{Colors.YELLOW}Checking for other accounts with limits...{Colors.RESET}")
        ok, msg = auto_switch_account(
            model_group=watch_state.get("model_group", ""),
            verify_quota=True,
            exhausted_email=watch_state.get("email") or None,
        )
        if ok:
            print(f"\n{Colors.GREEN}✨ {msg}{Colors.RESET}")
            print(f"{Colors.CYAN}🔄 Automatically resuming session...{Colors.RESET}\n")
            conv_id = watch_state.get("conv_id")
            if conv_id:
                current_cmd = [agy_bin, "--conversation", conv_id]
            time.sleep(0.8)
            continue

        print(f"{Colors.RED}❌ {msg}{Colors.RESET}")
        break


def execute_resume_session(session_id: str, auto_switch: bool = True):
    _run_agy_with_retry(["agy", "--conversation", session_id], auto_switch=auto_switch)


def execute_new_session(auto_switch: bool = True):
    _run_agy_with_retry(["agy"], auto_switch=auto_switch)
