"""Frame shared by agyhub's three views: orbit header, table sized to the terminal, optional preview."""

import shutil
from typing import Callable, List, NamedTuple, Optional, Sequence, Tuple

from agyhub.ui.colors import Colors
from agyhub.ui.orbit_header import LOGO_HEIGHT, orbit_header
from agyhub.ui.preview import preview_width
from agyhub.ui.text import fit

# Lines around the rows: blank, table frame (3), blank, update notice, prompt
_FRAME_HEIGHT = 7
_TEXT_ONLY_HEIGHT = 2
# Shrink the header rather than show fewer rows than this
_MIN_ROWS = 8
# The preview stays readable when a search leaves only one or two rows
_MIN_PREVIEW_H = 12
_MIN_REST_W = 16

_BLUE = '\033[38;5;39m'
_SELECTED = '\033[48;5;39m\033[38;5;232m'
_PILL_LEFT, _PILL_RIGHT = '\ue0b6', '\ue0b4'


class Column(NamedTuple):
    title: str
    width: int = 0  # 0: takes the rest of the line; exactly one column must


class Cell(NamedTuple):
    text: str
    style: str = ''
    # Colors the already fitted text, e.g. to highlight search matches
    paint: Optional[Callable[[str], str]] = None


def _terminal() -> Tuple[int, int]:
    size = shutil.get_terminal_size((120, 30))
    return size.columns, size.lines


def _header_room(lines: int, body_h: int) -> int:
    return max(_TEXT_ONLY_HEIGHT, lines - _FRAME_HEIGHT - body_h)


def rows_that_fit() -> int:
    """How many rows fit below the smallest header that still shows a useful number of them."""
    room = _terminal()[1] - _FRAME_HEIGHT
    header = LOGO_HEIGHT if room - LOGO_HEIGHT >= _MIN_ROWS else _TEXT_ONLY_HEIGHT
    return max(1, room - header)


def print_orbit_table(title: str, stats: str, columns: Sequence[Column], rows: Sequence[Sequence[Cell]],
                      first_number: int, selected_idx: int, empty: str = '', preview_title: str = '',
                      preview: Optional[Callable[[int, int], List[str]]] = None) -> None:
    """Clear the screen and draw a view. `preview(width, height)` renders the panel for the selected row."""
    total_w, total_h = _terminal()
    fixed = [column.width for column in columns]
    while 9 + sum(w + 3 for w in fixed if w) + _MIN_REST_W + 2 > total_w and max(fixed) > 8:
        fixed[fixed.index(max(fixed))] -= 1
    left_w = 9 + sum(w + 3 for w in fixed if w)
    preview_w = preview_width(total_w, left_w) if preview and rows else 0
    # One spare column on the right; the pill's round end needs it when there is no preview
    rest_w = max(_MIN_REST_W, total_w - left_w - (preview_w + 2 if preview_w else 1) - 1)
    widths = [w or rest_w for w in fixed]
    body_h = max(1, len(rows))
    if preview_w:
        body_h = max(body_h, min(_MIN_PREVIEW_H, rows_that_fit()))

    print('\033[2J\033[H', end='')
    for line in orbit_header(title, stats, total_w, _header_room(total_h, body_h)):
        print(line)
    print()

    heading = f"   {'#':<3}" + ''.join(f' │ {fit(c.title, w)}' for c, w in zip(columns, widths))
    rule = '─' * 7 + ''.join('{0}' + '─' * (w + 2) for w in widths)
    if preview_w:
        heading += f' │ {preview_title}'
        rule += '{0}' + '─' * (preview_w + 1)
    print(f'{Colors.DIM}{heading.rstrip()}{Colors.RESET}')
    print(f"{Colors.DIM}{rule.format('┼')}{Colors.RESET}")

    body = []
    for i, cells in enumerate(rows):
        number = f'{first_number + i:<3}'
        fitted = [fit(cell.text, w) for cell, w in zip(cells, widths)]
        if i == selected_idx:
            line = ' │ '.join([number] + fitted)
            body.append(f'  {_BLUE}{_PILL_LEFT}{_SELECTED}{line}{Colors.RESET}{_BLUE}{_PILL_RIGHT}{Colors.RESET}')
            continue
        painted = [f'{cell.style}{cell.paint(text) if cell.paint else text}{Colors.RESET}'
                   for cell, text in zip(cells, fitted)]
        body.append('   ' + ' │ '.join([f'{Colors.BOLD}{Colors.YELLOW}{number}{Colors.RESET}'] + painted) + ' ')
    if not rows:
        body.append(f'   {Colors.YELLOW}{fit(empty, total_w - 4).rstrip()}{Colors.RESET}')

    if preview and preview_w:
        blank = ' ' * 7 + ''.join('│' + ' ' * (w + 2) for w in widths)
        body += [blank] * (body_h - len(body))
        body = [f'{row}│ {line}' for row, line in zip(body, preview(preview_w, body_h))]
    for row in body:
        print(row)
    print(f"{Colors.DIM}{rule.format('┴')}{Colors.RESET}\n")
