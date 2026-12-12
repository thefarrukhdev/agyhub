"""Interactive and one-shot handling of Claude Code sessions."""

import contextlib
import shutil
import sys
from typing import Dict, Iterator, List

from agyhub.core.claude import (
    ClaudeLaunchError,
    get_claude_sessions,
    get_live_session_ids,
    resume_claude_session,
    set_claude_name,
    set_claude_pin,
    set_claude_tag,
)
from agyhub.core.input import read_key
from agyhub.core.session import resolve_session_selection
from agyhub.core.updater import UpdateCheck, perform_update
from agyhub.i18n.manager import _t
from agyhub.ui.claude_table import print_claude_table, rows_that_fit
from agyhub.ui.colors import Colors
from agyhub.ui.text import fit

_BACKSPACE = ('\x7f', '\x08')
_ENTER = ('\n', '\r')


@contextlib.contextmanager
def _screen(enter: str, leave: str) -> Iterator[None]:
    sys.stdout.write(enter)
    sys.stdout.flush()
    try:
        yield
    finally:
        sys.stdout.write(leave)
        sys.stdout.flush()


def _own_screen():
    """Draw on the terminal's alternate screen, so the user's shell output is back on exit."""
    return _screen('\033[?1049h', '\033[?1049l')


def _shell_screen():
    """Back to the normal screen while another program, such as Claude, uses the terminal."""
    return _screen('\033[?1049l', '\033[?1049h')


def _ask(prompt: str) -> str:
    print(f'\n {Colors.CYAN}{prompt}{Colors.RESET} ', end='')
    sys.stdout.flush()
    return input().strip()


def _confirm_if_live(session: Dict) -> bool:
    """Two Claudes writing to one conversation get in each other's way: ask before opening a second."""
    if session['id'] not in get_live_session_ids():
        return True
    return _ask(_t('claude_live_confirm')).casefold() in ('y', 'yes', 'h', 'ha', 'д', 'да')


def resume(session: Dict) -> int:
    print(f"\n{Colors.GREEN}{_t('claude_resume_msg', title=session['prompt'], path=session['cwd'])}{Colors.RESET}\n")
    sys.stdout.flush()
    try:
        return resume_claude_session(session)
    except ClaudeLaunchError as e:
        print(f'{Colors.RED}{_t(e.key, **e.params)}{Colors.RESET}')
        return 1


def run_claude_command(args) -> int:
    """Handle a selection or --list without the interactive table. Returns the exit code."""
    sessions = get_claude_sessions(args.search or '')

    if not args.select:
        limit = args.number if args.number > 0 else max(1, len(sessions))
        pages = max(1, -(-len(sessions) // limit))
        page = max(1, min(args.page, pages))
        start = (page - 1) * limit
        print_claude_table(sessions[start:start + limit], len(sessions), start, page, pages,
                           search_query=args.search or '', interactive=False)
        return 0

    session = resolve_session_selection(args.select, sessions)
    if not session:
        print(f"{Colors.RED}{_t('error_not_found')}{Colors.RESET}")
        return 1

    short_id = session['id'][:8]
    if args.tag is None and args.name is None and not (args.untag or args.pin or args.unpin):
        if sys.stdin.isatty() and not _confirm_if_live(session):
            return 1
        return resume(session)
    if args.name is not None:
        set_claude_name(session['id'], args.name)
        message = _t('claude_renamed', id=short_id, name=args.name) if args.name else _t('claude_unnamed', id=short_id)
        print(f'{Colors.GREEN}{message}{Colors.RESET}')
    if args.tag is not None or args.untag:
        tag = '' if args.untag else args.tag
        set_claude_tag(session['id'], tag)
        message = _t('success_tagged', id=short_id, tag=tag) if tag else _t('success_untagged', id=short_id)
        print(f'{Colors.GREEN}{message}{Colors.RESET}')
    if args.pin or args.unpin:
        set_claude_pin(session['id'], args.pin)
        print(f"{Colors.GREEN}{_t('success_pinned' if args.pin else 'success_unpinned', id=short_id)}{Colors.RESET}")
    return 0


def run_claude_view(limit: int, search: str = '') -> None:
    """Run the interactive table until the user quits."""
    update = UpdateCheck().start()
    with _own_screen():
        _run_table(limit, search, update)


def _run_table(limit: int, query: str, update: UpdateCheck) -> None:
    searching = False
    number = ''
    selected = 0  # index into the full filtered list; the page follows from it
    follow = ''  # session to keep the cursor on when the order changes
    sync = True

    while True:
        sessions: List[Dict] = get_claude_sessions(query, sync=sync)
        sync = False
        if follow:
            selected = next((i for i, s in enumerate(sessions) if s['id'] == follow), selected)
            follow = ''
        total = len(sessions)
        size = min(limit, rows_that_fit()) if limit > 0 else rows_that_fit()
        selected = max(0, min(selected, total - 1))
        page = selected // size
        start = page * size
        pages = max(1, -(-total // size))
        notice = _t('claude_update', version=update.version) if update.version else ''
        print_claude_table(sessions[start:start + size], total, start, page + 1, pages,
                           search_query=query, selected_idx=selected - start, notice=notice)

        if searching:
            print(f" {Colors.BOLD}{Colors.CYAN}{_t('claude_search')}{Colors.RESET} {query}", end='')
        else:
            keys = fit(_t('claude_keys'), shutil.get_terminal_size((120, 30)).columns - 2).rstrip()
            print(f' {Colors.DIM}{keys}{Colors.RESET}')
            print(f' {Colors.BOLD}{Colors.MAGENTA}▶ {Colors.RESET}{number}', end='')
        sys.stdout.flush()

        key = read_key(wake=None if notice else update.found)

        if not key:  # an update was found: redraw to show it
            continue
        elif key == '\x1b[A':
            selected -= 1
        elif key == '\x1b[B':
            selected += 1
        elif key == '\x1b[C' and page + 1 < pages:
            selected = start + size
        elif key == '\x1b[D' and page > 0:
            selected = start - size
        elif searching:
            if key == '\x1b':
                searching, query = False, ''
            elif key in _ENTER:
                searching = False
            elif key in _BACKSPACE:
                query, selected = query[:-1], 0
            elif len(key) == 1 and key.isprintable():
                query, selected = query + key, 0
        elif key in _ENTER:
            index = int(number) - 1 if number else selected
            number = ''
            if 0 <= index < total and _confirm_if_live(sessions[index]):
                follow = sessions[index]['id']
                with _shell_screen():
                    if resume(sessions[index]) != 0:
                        # Keep the error readable instead of drawing over it
                        print(f"\n{Colors.DIM}{_t('claude_any_key')}{Colors.RESET}")
                        sys.stdout.flush()
                        read_key()
                sync = True
        elif key in _BACKSPACE:
            number = number[:-1]
        elif key in '0123456789' and len(key) == 1:
            number += key
        elif key == '\x1b' and (number or query):
            number, query = '', ''
        elif key in ('q', 'Q', '\x1b', '\x04'):
            return
        elif key == 's':
            searching, number = True, ''
        elif key == 'u' and update.version:
            with _shell_screen():
                perform_update()
        elif key == 'r' and sessions:
            follow = sessions[selected]['id']
            set_claude_name(follow, _ask(_t('claude_name_prompt')))
        elif key == 't' and sessions:
            follow = sessions[selected]['id']
            set_claude_tag(follow, _ask(_t('claude_tag_prompt')))
        elif key == 'p' and sessions:
            follow = sessions[selected]['id']
            set_claude_pin(follow, not sessions[selected]['pinned'])
