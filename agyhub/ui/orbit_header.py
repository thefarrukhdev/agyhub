"""agyhub header: the Antigravity logo afloat in space, above the horizon of a planet."""

import math
from typing import Dict, List, Optional, Tuple

from agyhub.ui.canvas import Canvas, Color, foreground, mix, write_over
from agyhub.ui.colors import Colors
from agyhub.ui.text import fit

# The logo as Antigravity CLI draws it: two pixels per character, the colors are its own
_LOGO = (
    '     \x1b[38;2;219;177;49m▄\x1b[38;2;242;146;46;48;2;246;145;46m▀\x1b[38;2;240;114;54;48;2;243;115;55m▀\x1b[38;2;240;88;59;49m▄\x1b[m     ',
    '    \x1b[38;2;158;195;69;48;2;134;198;78m▀\x1b[38;2;181;180;62;48;2;117;180;94m▀\x1b[38;2;226;153;61;48;2;204;149;77m▀\x1b[38;2;246;122;52;48;2;239;121;71m▀\x1b[38;2;248;106;53;48;2;225;102;82m▀\x1b[38;2;239;84;66;48;2;225;79;89m▀\x1b[m    ',
    '   \x1b[38;2;124;194;81;48;2;128;198;84m▀\x1b[38;2;113;194;92;48;2;84;184;129m▀\x1b[38;2;92;169;143;48;2;64;151;222m▀\x1b[38;2;92;145;179;49m▀\x1b[38;2;131;115;176m▀\x1b[38;2;116;111;195;48;2;74;126;228m▀\x1b[38;2;153;93;168;48;2;112;110;206m▀\x1b[38;2;156;91;151;48;2;143;100;180m▀\x1b[m   ',
    '  \x1b[38;2;109;198;148m▄\x1b[38;2;97;195;125;48;2;98;186;213m▀\x1b[38;2;67;174;171;48;2;71;168;220m▀\x1b[m    \x1b[38;2;74;128;234;48;2;61;137;251m▀\x1b[38;2;108;115;216;48;2;74;129;240m▀\x1b[38;2;101;121;225;49m▄\x1b[m  ',
    ' \x1b[38;2;103;185;244m▄\x1b[38;2;107;199;163;48;2;100;182;246m▀\x1b[38;2;100;182;246;49m▀\x1b[m      \x1b[38;2;56;134;251m▀\x1b[38;2;72;129;244;48;2;56;131;249m▀\x1b[38;2;61;133;252;49m▄\x1b[m ',
)
_LOGO_W = 14
LOGO_HEIGHT = len(_LOGO)

# (row, position as a share of the width, glyph, brightness)
_STARS = (
    (0, 0.03, '·', 0.6), (0, 0.16, '*', 0.5), (0, 0.33, '·', 0.9), (0, 0.47, '*', 1.0), (0, 0.71, '·', 0.6),
    (0, 0.985, '·', 0.9), (1, 0.24, '·', 0.4), (1, 0.40, '·', 0.5), (1, 0.64, '*', 0.6), (1, 0.79, '·', 0.8),
    (2, 0.53, '·', 0.7), (2, 0.69, '·', 0.4), (3, 0.005, '*', 0.8), (3, 0.45, '·', 0.4), (3, 0.60, '·', 1.0),
    (3, 0.76, '*', 0.9), (4, 0.28, '*', 0.7), (4, 0.39, '·', 0.8), (4, 0.51, '·', 0.5), (4, 0.67, '·', 0.6),
    (4, 0.985, '*', 0.6), (5, 0.17, '·', 0.6), (5, 0.34, '·', 0.4), (5, 0.57, '*', 0.4), (5, 0.77, '·', 0.5),
)
_SPACE: Color = (34, 38, 54)
_WHITE: Color = (255, 255, 255)
_BLUE: Color = (66, 133, 244)
_VIOLET: Color = (150, 92, 190)
_ORANGE: Color = (250, 140, 60)
_RING: Color = (226, 200, 160)

_PLANET_W, _PLANET_H = 33, 13  # pixels
_PLANET_R = 5.6
_RING_TILT = math.radians(-11)

_LOGO_ROW, _LOGO_COL = 1, 2
_TEXT_COL = _LOGO_COL + _LOGO_W + 2
_HORIZON_ROWS = 2
SCENE_HEIGHT = 8
MIN_SCENE_WIDTH = 96  # below this the planet would leave too little room for the title


def _planet() -> List[List[Optional[Color]]]:
    """A ringed planet in the logo's colors, lit from the upper left."""
    grid: List[List[Optional[Color]]] = [[None] * _PLANET_W for _ in range(_PLANET_H)]
    cx, cy = (_PLANET_W - 1) / 2, (_PLANET_H - 1) / 2
    for y in range(_PLANET_H):
        for x in range(_PLANET_W):
            dx, dy = x - cx, y - cy
            color: Optional[Color] = None
            distance = math.hypot(dx, dy)
            if distance <= _PLANET_R:
                height = (dy + _PLANET_R) / (2 * _PLANET_R)
                base = mix(_ORANGE, _VIOLET, height * 2) if height < 0.5 else mix(_VIOLET, _BLUE, height * 2 - 1)
                depth = math.sqrt(max(0.0, _PLANET_R ** 2 - distance ** 2))
                light = (-0.55 * dx - 0.5 * dy + 0.67 * depth) / _PLANET_R
                color = mix(_SPACE, base, 0.35 + 0.75 * max(0.0, light))
            # Coordinates along and across the tilted ring
            along = dx * math.cos(_RING_TILT) + dy * math.sin(_RING_TILT)
            across = dy * math.cos(_RING_TILT) - dx * math.sin(_RING_TILT)
            orbit = math.hypot(along / 15.8, across / 3.4)
            in_front = across > 0 or distance > _PLANET_R
            if 0.79 <= orbit <= 1.0 and in_front:
                color = mix(_RING, _VIOLET, 0.15 + 0.55 * (along + 15.8) / 31.6)
            grid[y][x] = color
    return grid


def _horizon(width: int) -> Dict[Tuple[int, int], Color]:
    """The edge of a planet below: a shallow arc, brightest in the middle."""
    points = {}
    dots, depth = width * 2, _HORIZON_ROWS * 4 - 1
    for x in range(dots):
        share = abs(2 * x / (dots - 1) - 1)
        points[x, round(depth * share ** 2)] = mix((120, 190, 255), _SPACE, share ** 1.5)
    return points


def _shooting_star(width: int) -> Dict[Tuple[int, int], Color]:
    start = int(width * 0.55) * 2
    return {(start + i, 7 - i // 3): mix(_SPACE, _WHITE, i / 20) for i in range(21)}


def _scene(width: int, text_width: int) -> List[str]:
    canvas = Canvas(width, SCENE_HEIGHT)
    for row, share, glyph, brightness in _STARS:
        canvas.put(row, int(share * (width - 1)), glyph, foreground(mix(_SPACE, _WHITE, brightness)))
    planet_col = width - _PLANET_W - 4
    for row in range((_PLANET_H + 1) // 2):  # no stars in front of the planet or inside its ring
        for col in range(planet_col - 1, planet_col + _PLANET_W + 1):
            canvas.clear(row, col)
    canvas.pixels(_planet(), 0, planet_col)
    for row in range(_LOGO_ROW, _LOGO_ROW + LOGO_HEIGHT):
        for col in range(_LOGO_COL, _TEXT_COL + text_width + 2):
            canvas.clear(row, col)
    canvas.draw(['▁▂▂▂▂▁'], _LOGO_ROW + LOGO_HEIGHT, _LOGO_COL + 4, foreground(mix(_SPACE, _BLUE, 0.25)))
    canvas.dots(_shooting_star(width), 0)
    canvas.dots(_horizon(width), SCENE_HEIGHT - _HORIZON_ROWS)
    return canvas.lines()


def orbit_header(title: str, stats: str, columns: int, max_height: int) -> List[str]:
    """Header lines, at most `max_height`: the whole scene, the logo alone, or just the text."""
    texts = ((Colors.BOLD, title), (Colors.DIM, stats))

    if columns >= MIN_SCENE_WIDTH and max_height >= SCENE_HEIGHT:
        width = columns - 1
        room = width - _PLANET_W - 5 - _TEXT_COL
        fitted = [(style, fit(text, room).rstrip()) for style, text in texts]
        lines = _scene(width, max(len(text) for _, text in fitted))
        for i, logo_line in enumerate(_LOGO):
            lines[_LOGO_ROW + i] = write_over(lines[_LOGO_ROW + i], _LOGO_COL, logo_line)
        for i, (style, text) in enumerate(fitted):
            row = _LOGO_ROW + 1 + i
            lines[row] = write_over(lines[row], _TEXT_COL, style + text)
        return lines

    if max_height >= LOGO_HEIGHT:
        room = max(1, columns - _TEXT_COL - 1)
        lines = [' ' * _LOGO_COL + line + Colors.RESET for line in _LOGO]
        for i, (style, text) in enumerate(texts):
            lines[1 + i] += f'  {style}{fit(text, room).rstrip()}{Colors.RESET}'
        return lines

    return [f' {style}{fit(text, columns - 2).rstrip()}{Colors.RESET}' for style, text in texts]
