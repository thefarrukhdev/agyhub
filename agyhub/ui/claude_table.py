import re
import shutil
from typing import Dict, List

from agyhub.i18n.manager import _t
from agyhub.ui.claude_header import LOGO_HEIGHT, SCENE_HEIGHT, SELECTED, claude_header
from agyhub.ui.colors import Colors
from agyhub.ui.text import fit

_TIME_W = 14
_PROJECT_W = 22
# Lines around the rows: blank, table frame (3), blank, key help, prompt
_FRAME_HEIGHT = 7


def rows_that_fit() -> int:
    """How many sessions fit on screen below the small header."""
    return max(1, shutil.get_terminal_size((120, 30)).lines - LOGO_HEIGHT - _FRAME_HEIGHT)


def print_claude_table(sessions: List[Dict], total_count: int, start_idx: int, page: int,
                       total_pages: int, search_query: str = '', selected_idx: int = -1,
                       interactive: bool = True) -> None:
    """Render Claude Code sessions from all projects, sized to the terminal."""
    if interactive:
        print('\033[2J\033[H', end='')

    columns, rows = shutil.get_terminal_size((120, 30))
    title_w = max(20, columns - (3 + 3 + 3 + _TIME_W + 3 + _PROJECT_W + 3) - 1)

    heading = _t('claude_title')
    if search_query:
        heading += _t('search_suffix', query=search_query)
    stats = _t('total_chats_page', count=total_count, page=page, total=max(1, total_pages))
    scene_fits = rows >= SCENE_HEIGHT + _FRAME_HEIGHT + max(1, len(sessions))
    for line in claude_header(heading, stats, columns, with_scene=interactive and scene_fits):
        print(line)
    print()

    header = f"   {'#':<3} │ {fit(_t('col_time'), _TIME_W)} │ {fit(_t('claude_col_project'), _PROJECT_W)} │ {_t('claude_col_title')}"
    rule = '─' * 7 + '{0}' + '─' * (_TIME_W + 2) + '{0}' + '─' * (_PROJECT_W + 2) + '{0}' + '─' * (title_w + 1)
    print(f'{Colors.DIM}{header}{Colors.RESET}')
    print(f"{Colors.DIM}{rule.format('┼')}{Colors.RESET}")

    if not sessions:
        message = _t('claude_no_match') if search_query else _t('claude_no_sessions')
        print(f'   {Colors.YELLOW}{message}{Colors.RESET}')

    words = [re.escape(word) for word in search_query.split()]
    highlight = re.compile('|'.join(words), re.IGNORECASE) if words else None

    for i, session in enumerate(sessions):
        label = ('* ' if session['pinned'] else '') + (f"[{session['tag']}] " if session['tag'] else '')
        title = fit(label + session['prompt'], title_w)
        number = f'{start_idx + i + 1:<3}'
        when = fit(session['relative'], _TIME_W)
        project = fit(session['project'], _PROJECT_W)

        if i == selected_idx:
            print(f'{SELECTED}   {number} │ {when} │ {project} │ {title}{Colors.RESET}')
            continue
        if highlight:
            title = highlight.sub(lambda m: f'{Colors.BOLD}{Colors.MAGENTA}{m.group(0)}{Colors.RESET}', title)
        print(f'   {Colors.BOLD}{Colors.YELLOW}{number}{Colors.RESET} │ {Colors.CYAN}{when}{Colors.RESET} │ '
              f'{Colors.GREEN}{project}{Colors.RESET} │ {title}')

    print(f"{Colors.DIM}{rule.format('┴')}{Colors.RESET}\n")
