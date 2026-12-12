"""
Claude Code sessions, read from ~/.claude/projects/<project>/<session-id>.jsonl.

Transcripts are only ever read. Parsed data, tags and pins live in AgyHub's own
database. The transcript format is internal to Claude Code and may change, so
unknown or malformed lines are skipped instead of raising.
"""

import json
import os
import re
import shutil
import sqlite3
import subprocess
from contextlib import closing
from pathlib import Path
from typing import Dict, List, Optional, Tuple

from agyhub.core.session import get_relative_time

DB_PATH = Path.home() / '.gemini' / 'agyhub_claude.db'

# Bump when parse_transcript() changes, so cached rows are parsed again.
_PARSER_VERSION = 1

# claude_meta holds user data (tags, pins) and must never be dropped;
# claude_sessions is a cache that can always be rebuilt from the transcripts.
_DDL = """
CREATE TABLE IF NOT EXISTS claude_sessions (
    session_id TEXT PRIMARY KEY,
    path       TEXT NOT NULL,
    mtime_ns   INTEGER NOT NULL,
    size       INTEGER NOT NULL,
    title      TEXT NOT NULL,
    cwd        TEXT NOT NULL,
    branch     TEXT NOT NULL,
    haystack   TEXT NOT NULL
);
CREATE TABLE IF NOT EXISTS claude_meta (
    session_id TEXT PRIMARY KEY,
    tag        TEXT NOT NULL DEFAULT '',
    pinned     INTEGER NOT NULL DEFAULT 0
);
"""

_NOISE_BLOCK_RE = re.compile(
    r'<(system-reminder|local-command-[a-z]+|command-[a-z]+|task-notification|bash-[a-z]+)\b[^>]*>.*?</\1>',
    re.DOTALL,
)
_PLACEHOLDER_RE = re.compile(r'\[Image[^\]]*\]|\[Request interrupted by user[^\]]*\]')
_ANSI_RE = re.compile(r'\x1b(?:\[[0-?]*[ -/]*[@-~]|\][^\x07\x1b]*(?:\x07|\x1b\\)|.)', re.DOTALL)


class ClaudeLaunchError(Exception):
    """Claude Code could not be started. `key` is a translation key."""

    def __init__(self, key: str, **params: str) -> None:
        super().__init__(key)
        self.key = key
        self.params = params


def claude_projects_dir() -> Path:
    config_dir = os.environ.get('CLAUDE_CONFIG_DIR')
    return (Path(config_dir) if config_dir else Path.home() / '.claude') / 'projects'


def clean_text(text: str) -> str:
    """Collapse whitespace and drop escape/control characters that could corrupt the terminal."""
    collapsed = ' '.join(_ANSI_RE.sub('', text).split())
    return ''.join(ch for ch in collapsed if ch.isprintable())


def _user_text(entry: Dict) -> str:
    """Text the user typed in this transcript entry, or '' for tool results and injected content."""
    if entry.get('isMeta') or entry.get('isSidechain'):
        return ''
    origin = entry.get('origin')
    if isinstance(origin, dict) and origin.get('kind') not in (None, 'human'):
        return ''
    message = entry.get('message')
    content = message.get('content') if isinstance(message, dict) else None
    if isinstance(content, list):
        content = '\n'.join(
            str(block.get('text') or '')
            for block in content
            if isinstance(block, dict) and block.get('type') == 'text'
        )
    if not isinstance(content, str):
        return ''
    return clean_text(_PLACEHOLDER_RE.sub(' ', _NOISE_BLOCK_RE.sub(' ', content)))


def _project_dir_name(cwd: str) -> str:
    """Claude Code's folder name for a project path."""
    return re.sub(r'[^A-Za-z0-9]', '-', cwd)


def _path_below_home(cwd: str) -> str:
    """Searching for the user name should not match every session through /home/<user>."""
    home = str(Path.home())
    return cwd[len(home):] if cwd == home or cwd.startswith(home + os.sep) else cwd


def parse_transcript(path: Path) -> Optional[Dict[str, str]]:
    """Extract title, start directory, branch and searchable text. None if the user never typed anything."""
    custom_title = ai_title = cwd = branch = ''
    cwd_is_project = False
    prompts: List[str] = []

    with open(path, 'r', encoding='utf-8', errors='replace') as f:
        for line in f:
            try:
                entry = json.loads(line)
            except (ValueError, RecursionError):
                continue
            if not isinstance(entry, dict):
                continue

            # A session can move between directories, but `claude --resume` only
            # finds it from the one it started in, which names the parent folder.
            entry_cwd = entry.get('cwd')
            if isinstance(entry_cwd, str) and entry_cwd and not cwd_is_project:
                cwd_is_project = _project_dir_name(entry_cwd) == path.parent.name
                if cwd_is_project or not cwd:
                    cwd = entry_cwd

            if isinstance(entry.get('gitBranch'), str):
                branch = entry['gitBranch']

            kind = entry.get('type')
            if kind == 'custom-title':
                custom_title = clean_text(str(entry.get('customTitle') or '')) or custom_title
            elif kind == 'ai-title':
                ai_title = clean_text(str(entry.get('aiTitle') or '')) or ai_title
            elif kind == 'user':
                text = _user_text(entry)
                if text:
                    prompts.append(text)

    if not prompts:
        return None
    title = custom_title or ai_title or prompts[0][:300]
    return {
        'title': title,
        'cwd': cwd,
        'branch': clean_text(branch),
        # casefold() here because SQLite's lower() only handles ASCII, not Cyrillic
        'haystack': '\n'.join([title, _path_below_home(cwd), branch] + prompts).casefold(),
    }


def _connect() -> sqlite3.Connection:
    DB_PATH.parent.mkdir(parents=True, exist_ok=True)
    conn = sqlite3.connect(str(DB_PATH), timeout=10)
    conn.row_factory = sqlite3.Row
    if conn.execute('PRAGMA user_version').fetchone()[0] != _PARSER_VERSION:
        conn.execute('DROP TABLE IF EXISTS claude_sessions')
        conn.execute(f'PRAGMA user_version = {_PARSER_VERSION}')
    conn.executescript(_DDL)
    # The cache contains prompt text: keep it as private as the transcripts.
    try:
        os.chmod(DB_PATH, 0o600)
    except OSError:
        pass
    return conn


def _sync(conn: sqlite3.Connection) -> None:
    """Parse new and changed transcripts, forget deleted ones."""
    cached: Dict[str, Tuple[str, int, int]] = {
        row['session_id']: (row['path'], row['mtime_ns'], row['size'])
        for row in conn.execute('SELECT session_id, path, mtime_ns, size FROM claude_sessions')
    }

    on_disk: Dict[str, Tuple[str, int, int]] = {}
    for path in claude_projects_dir().glob('*/*.jsonl'):
        try:
            stat = path.stat()
        except OSError:
            continue
        known = on_disk.get(path.stem)
        if known is None or stat.st_mtime_ns > known[1]:
            on_disk[path.stem] = (str(path), stat.st_mtime_ns, stat.st_size)

    for session_id, state in on_disk.items():
        if cached.get(session_id) == state:
            continue
        try:
            parsed = parse_transcript(Path(state[0]))
        except OSError:
            continue
        # Sessions without prompts are stored with an empty haystack, so they
        # are not parsed again on every refresh.
        info = parsed or {'title': '', 'cwd': '', 'branch': '', 'haystack': ''}
        conn.execute(
            'INSERT OR REPLACE INTO claude_sessions VALUES (?, ?, ?, ?, ?, ?, ?, ?)',
            (session_id,) + state + (info['title'], info['cwd'], info['branch'], info['haystack']),
        )

    conn.executemany(
        'DELETE FROM claude_sessions WHERE session_id = ?',
        [(session_id,) for session_id in cached if session_id not in on_disk],
    )
    conn.commit()


def get_claude_sessions(search_query: str = '', sync: bool = True) -> List[Dict]:
    """
    Sessions from every project, pinned first, then newest first. Every word of
    the query must occur in the title, path, branch, tag or the user's messages.
    Pass sync=False to query the cache without looking at the disk.
    """
    with closing(_connect()) as conn:
        if sync:
            _sync(conn)
        rows = conn.execute(
            """
            SELECT s.*, coalesce(m.tag, '') AS tag, coalesce(m.pinned, 0) AS pinned
            FROM claude_sessions s LEFT JOIN claude_meta m USING (session_id)
            WHERE s.haystack != ''
            ORDER BY pinned DESC, s.mtime_ns DESC
            """
        ).fetchall()

    words = (search_query or '').casefold().split()
    sessions = []
    for row in rows:
        text = row['haystack'] + '\n' + row['tag'].casefold()
        if not all(word in text for word in words):
            continue
        mtime = row['mtime_ns'] / 1e9
        sessions.append({
            'id': row['session_id'],
            'prompt': row['title'],
            'cwd': row['cwd'],
            'project': clean_text(project_label(row['cwd'])),
            'branch': row['branch'],
            'mtime': mtime,
            'relative': get_relative_time(mtime),
            'tag': row['tag'],
            'pinned': bool(row['pinned']),
        })
    return sessions


def project_label(cwd: str) -> str:
    if not cwd:
        return '?'
    return '~' if Path(cwd) == Path.home() else Path(cwd).name or cwd


def set_claude_tag(session_id: str, tag: str) -> None:
    _set_meta(session_id, 'tag', clean_text(tag))


def set_claude_pin(session_id: str, pinned: bool) -> None:
    _set_meta(session_id, 'pinned', int(pinned))


def _set_meta(session_id: str, column: str, value) -> None:
    assert column in ('tag', 'pinned')
    with closing(_connect()) as conn:
        conn.execute('INSERT OR IGNORE INTO claude_meta (session_id) VALUES (?)', (session_id,))
        conn.execute(f'UPDATE claude_meta SET {column} = ? WHERE session_id = ?', (value, session_id))
        conn.commit()


def resume_claude_session(session: Dict) -> int:
    """Open the session with `claude --resume` in the directory it started in. Returns the exit code."""
    claude_bin = shutil.which('claude')
    if not claude_bin:
        raise ClaudeLaunchError('claude_not_installed')
    if not session['cwd'] or not Path(session['cwd']).is_dir():
        raise ClaudeLaunchError('claude_dir_missing', path=session['cwd'] or '?')
    return subprocess.call([claude_bin, '--resume', session['id']], cwd=session['cwd'])
