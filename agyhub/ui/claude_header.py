"""claudehub header: Claude's mascot under a night sky, after Claude Code's welcome screen."""

from typing import List

from agyhub.ui.colors import Colors
from agyhub.ui.text import fit

_CLAWD = (
    ' ▐▛███▜▌ ',
    '▝▜█████▛▘',
    '  ▘▘ ▝▝  ',
)
_MOON = (
    '   █████▓▓░  ',
    ' ███▓░     ░░',
    '███▓░        ',
    '███▓░        ',
    ' ██▓░░      ▓',
    '   ░▓▓███▓▓░ ',
)
_CLOUD = (
    '         ░░░░░░       ',
    ' ░░░   ░░░░░░░░░░     ',
    '░░░░░░░░░░░░░░░░░░░   ',
)
# (row, position as a share of the width, is bright)
_STARS = (
    (0, 0.04, True), (0, 0.30, False), (0, 0.55, True), (0, 0.97, False),
    (1, 0.14, False), (1, 0.66, False), (2, 0.02, False), (2, 0.50, True),
    (2, 0.94, True), (3, 0.17, True), (3, 0.62, False), (3, 0.72, True),
)

_ORANGE = '\033[38;2;215;119;87m'
SELECTED = '\033[48;2;215;119;87m\033[38;5;232m'
_MOONLIGHT = '\033[38;2;240;230;200m'
_STARLIGHT = '\033[1;38;2;255;255;255m'
_HAZE = '\033[38;2;110;115;135m'

_CLAWD_COL = 2
_TEXT_COL = _CLAWD_COL + len(_CLAWD[0]) + 3
_CLAWD_ROW = 4
SCENE_HEIGHT = 8
LOGO_HEIGHT = len(_CLAWD)
MIN_SCENE_WIDTH = 76


def _scene(width: int) -> List[str]:
    """The sky as rendered lines; the text area next to the mascot is left blank."""
    height = SCENE_HEIGHT - 1
    chars = [[' '] * width for _ in range(height)]
    styles = [[''] * width for _ in range(height)]

    def draw(art, row: int, col: int, style: str) -> None:
        for y, line in enumerate(art):
            for x, ch in enumerate(line):
                if ch != ' ':
                    chars[row + y][col + x] = ch
                    styles[row + y][col + x] = style

    moon_col = width - len(_MOON[0]) - 5
    for row, share, bright in _STARS:
        draw('*', row, int(share * (width - 1)), _STARLIGHT if bright else _HAZE)
    draw(_CLOUD, 0, int(width * 0.2), _HAZE)
    draw(_MOON, 0, moon_col, _MOONLIGHT)
    draw(_CLAWD, _CLAWD_ROW, _CLAWD_COL, _ORANGE)

    lines = []
    for row in range(height):
        out, current = '', ''
        for ch, style in zip(chars[row], styles[row]):
            if style != current:
                out += Colors.RESET + style
                current = style
            out += ch
        lines.append(out + Colors.RESET)
    return lines


def claude_header(title: str, stats: str, columns: int, with_scene: bool) -> List[str]:
    """Header lines; falls back to the mascot alone when there is no room for the sky."""
    texts = ((Colors.BOLD, title), (Colors.DIM, stats))

    if not with_scene or columns < MIN_SCENE_WIDTH:
        room = max(1, columns - _TEXT_COL - 1)
        lines = []
        for i, art in enumerate(_CLAWD):
            style, text = texts[i] if i < len(texts) else ('', '')
            lines.append(f"{' ' * _CLAWD_COL}{_ORANGE}{art}{Colors.RESET}   {style}{fit(text, room).rstrip()}{Colors.RESET}")
        return lines

    width = columns - 1
    room = width - len(_MOON[0]) - 5 - _TEXT_COL - 2
    lines = _scene(width)
    for i, (style, text) in enumerate(texts):
        # Absolute column: the row already contains color codes, so it cannot be sliced
        lines[_CLAWD_ROW + i] += f'\r\033[{_TEXT_COL}C{style}{fit(text, room).rstrip()}{Colors.RESET}'
    lines.append(f"{_HAZE}{'…' * width}{Colors.RESET}")
    return lines
