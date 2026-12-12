"""Interactive and one-shot handling of Claude Code sessions."""

import sys
from typing import Dict, List

from agyhub.core.claude import (
    ClaudeLaunchError,
    get_claude_sessions,
    resume_claude_session,
    set_claude_pin,
    set_claude_tag,
)
from agyhub.core.input import read_key
from agyhub.core.session import resolve_session_selection
from agyhub.i18n.manager import _t
from agyhub.ui.claude_table import print_claude_table, rows_that_fit
from agyhub.ui.colors import Colors

_BACKSPACE = ('\x7f', '\x08')
_ENTER = ('\n', '\r')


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
    if args.tag is None and not (args.untag or args.pin or args.unpin):
        return resume(session)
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
    """Run the interactive table until a session is resumed or the user quits."""
    query = search
    searching = False
    number = ''
    selected = 0  # index into the full filtered list; the page follows from it
    sync = True

    while True:
        sessions: List[Dict] = get_claude_sessions(query, sync=sync)
        sync = False
        total = len(sessions)
        size = min(limit, rows_that_fit()) if limit > 0 else rows_that_fit()
        selected = max(0, min(selected, total - 1))
        page = selected // size
        start = page * size
        pages = max(1, -(-total // size))
        print_claude_table(sessions[start:start + size], total, start, page + 1, pages,
                           search_query=query, selected_idx=selected - start)

        if searching:
            print(f" {Colors.BOLD}{Colors.CYAN}{_t('claude_search')}{Colors.RESET} {query}", end='')
        else:
            print(f" {Colors.DIM}{_t('claude_keys')}{Colors.RESET}")
            print(f' {Colors.BOLD}{Colors.MAGENTA}▶ {Colors.RESET}{number}', end='')
        sys.stdout.flush()

        key = read_key()

        if key == '\x1b[A':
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
            if 0 <= index < total:
                if resume(sessions[index]) == 0:
                    return
                # Keep the error readable instead of redrawing over it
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
        elif key == 't' and sessions:
            print(f"\n {Colors.CYAN}{_t('claude_tag_prompt')}{Colors.RESET} ", end='')
            sys.stdout.flush()
            set_claude_tag(sessions[selected]['id'], input().strip())
        elif key == 'p' and sessions:
            session_id = sessions[selected]['id']
            set_claude_pin(session_id, not sessions[selected]['pinned'])
            # Pinning reorders the list: keep the cursor on the same session
            ids = [s['id'] for s in get_claude_sessions(query, sync=False)]
            selected = ids.index(session_id)
