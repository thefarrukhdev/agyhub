import re
import shutil
from typing import Dict, List

from agyhub.i18n.manager import _t
from agyhub.ui.claude_header import LOGO_HEIGHT, SCENE_HEIGHT, SELECTED, claude_header
from agyhub.ui.claude_preview import preview_lines
from agyhub.ui.colors import Colors
from agyhub.ui.text import fit

_TIME_W = 14
_PROJECT_W = 22
# In a terminal tiled next to others the title needs the room more than the project does
_NARROW = 80
_NARROW_PROJECT_W = 10
# Lines around the rows: blank, table frame (3), blank, key help, prompt
_FRAME_HEIGHT = 7
# Columns in front of the title: number, time and project with their separators
_LEFT_W = 9 + (_TIME_W + 3) + (_PROJECT_W + 3)
_MIN_TITLE_W = 30
_MIN_PREVIEW_W = 44
_MAX_PREVIEW_W = 90
# The preview stays readable when a search leaves only one or two rows
_MIN_PREVIEW_H = 12


def rows_that_fit() -> int:
    """How many sessions fit on screen below the small header."""
    return max(1, shutil.get_terminal_size((120, 30)).lines - LOGO_HEIGHT - _FRAME_HEIGHT)


def _preview_width(columns: int) -> int:
    """Width of the preview column, 0 if the terminal is too narrow for one."""
    width = min(_MAX_PREVIEW_W, (columns - _LEFT_W) * 55 // 100)
    return width if width >= _MIN_PREVIEW_W and columns - _LEFT_W - width - 4 >= _MIN_TITLE_W else 0


def print_claude_table(sessions: List[Dict], total_count: int, start_idx: int, page: int,
                       total_pages: int, search_query: str = '', selected_idx: int = -1,
                       interactive: bool = True, notice: str = '') -> None:
    """Render Claude Code sessions from all projects, sized to the terminal."""
    if interactive:
        print('\033[2J\033[H', end='')

    columns, rows = shutil.get_terminal_size((120, 30))
    preview_w = _preview_width(columns) if interactive and sessions else 0
    project_w = _PROJECT_W if columns >= _NARROW else _NARROW_PROJECT_W
    left_w = _LEFT_W - _PROJECT_W + project_w
    title_w = max(20, columns - left_w - (preview_w + 3 if preview_w else 0) - 1)
    body_h = max(1, len(sessions))
    if preview_w:
        body_h = max(body_h, min(_MIN_PREVIEW_H, rows_that_fit()))

    heading = _t('claude_title')
    if search_query:
        heading += _t('search_suffix', query=search_query)
    stats = _t('total_chats_page', count=total_count, page=page, total=max(1, total_pages))
    scene_fits = rows >= SCENE_HEIGHT + _FRAME_HEIGHT + body_h
    for line in claude_header(heading, stats, columns, with_scene=interactive and scene_fits):
        print(line)
    print()

    header = (f"   {'#':<3} │ {fit(_t('col_time'), _TIME_W)} │ {fit(_t('claude_col_project'), project_w)}"
              f" │ {fit(_t('claude_col_title'), title_w)}")
    rule = '─' * 7 + '{0}' + '─' * (_TIME_W + 2) + '{0}' + '─' * (project_w + 2) + '{0}' + '─' * (title_w + 1)
    if preview_w:
        header += f" │ {_t('claude_col_preview')}"
        rule += '─{0}' + '─' * (preview_w + 1)
    print(f'{Colors.DIM}{header.rstrip()}{Colors.RESET}')
    print(f"{Colors.DIM}{rule.format('┼')}{Colors.RESET}")

    if not sessions:
        message = _t('claude_no_match') if search_query else _t('claude_no_sessions')
        print(f'   {Colors.YELLOW}{message}{Colors.RESET}')

    words = [re.escape(word) for word in search_query.split()]
    highlight = re.compile('|'.join(words), re.IGNORECASE) if words else None

    body = []
    for i, session in enumerate(sessions):
        label = ('* ' if session['pinned'] else '') + (f"[{session['tag']}] " if session['tag'] else '')
        title = fit(label + session['prompt'], title_w)
        number = f'{start_idx + i + 1:<3}'
        when = fit(session['relative'], _TIME_W)
        project = fit(session['project'], project_w)
        mark = '●' if session['live'] else ' '

        if i == selected_idx:
            body.append(f'{SELECTED} {mark} {number} │ {when} │ {project} │ {title}{Colors.RESET}')
            continue
        if highlight:
            title = highlight.sub(lambda m: f'{Colors.BOLD}{Colors.MAGENTA}{m.group(0)}{Colors.RESET}', title)
        body.append(f' {Colors.GREEN}{mark}{Colors.RESET} {Colors.BOLD}{Colors.YELLOW}{number}{Colors.RESET}'
                    f' │ {Colors.CYAN}{when}{Colors.RESET} │ {Colors.GREEN}{project}{Colors.RESET} │ {title}')

    if preview_w:
        empty = f"{' ' * 7}│{' ' * (_TIME_W + 2)}│{' ' * (project_w + 2)}│{' ' * (title_w + 1)}"
        body += [empty] * (body_h - len(body))
        preview = preview_lines(sessions[max(0, selected_idx)], preview_w, body_h)
        body = [f'{row} │ {line}' for row, line in zip(body, preview)]
    for row in body:
        print(row)

    print(f"{Colors.DIM}{rule.format('┴')}{Colors.RESET}")
    print(f' {Colors.BOLD}{Colors.YELLOW}{fit(notice, columns - 2).rstrip()}{Colors.RESET}' if notice else '')
