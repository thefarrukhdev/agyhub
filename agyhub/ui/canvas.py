"""A small character canvas for the pictures above the tables."""

from typing import Dict, List, Optional, Sequence, Tuple

from agyhub.ui.colors import Colors

Color = Tuple[int, int, int]

# Dots of a braille cell by (column, row)
_DOTS = ((0x01, 0x02, 0x04, 0x40), (0x08, 0x10, 0x20, 0x80))


def foreground(color: Color) -> str:
    return '\033[38;2;{};{};{}m'.format(*color)


def _background(color: Color) -> str:
    return '\033[48;2;{};{};{}m'.format(*color)


def mix(a: Color, b: Color, share: float) -> Color:
    """Colour between `a` (share 0) and `b` (share 1)."""
    share = max(0.0, min(1.0, share))
    return (round(a[0] + (b[0] - a[0]) * share),
            round(a[1] + (b[1] - a[1]) * share),
            round(a[2] + (b[2] - a[2]) * share))


class Canvas:
    """Cells that were never drawn stay empty, so a transparent terminal shows through them."""

    def __init__(self, width: int, height: int) -> None:
        self.width, self.height = width, height
        self._cells: Dict[Tuple[int, int], Tuple[str, str]] = {}

    def put(self, row: int, col: int, ch: str, style: str) -> None:
        if 0 <= row < self.height and 0 <= col < self.width:
            self._cells[row, col] = (ch, style)

    def clear(self, row: int, col: int) -> None:
        self._cells.pop((row, col), None)

    def draw(self, art: Sequence[str], row: int, col: int, style: str) -> None:
        for y, line in enumerate(art):
            for x, ch in enumerate(line):
                if ch != ' ':
                    self.put(row + y, col + x, ch, style)

    def pixels(self, grid: Sequence[Sequence[Optional[Color]]], row: int, col: int) -> None:
        """Draw square pixels, two per cell; None is transparent."""
        for y in range(0, len(grid), 2):
            for x, top in enumerate(grid[y]):
                bottom = grid[y + 1][x] if y + 1 < len(grid) else None
                if top and bottom:
                    self.put(row + y // 2, col + x, '▀', foreground(top) + _background(bottom))
                elif top:
                    self.put(row + y // 2, col + x, '▀', foreground(top))
                elif bottom:
                    self.put(row + y // 2, col + x, '▄', foreground(bottom))

    def dots(self, points: Dict[Tuple[int, int], Color], row: int) -> None:
        """Draw thin lines from braille dots at (x, y), 2x4 per cell, where nothing else was drawn."""
        cells: Dict[Tuple[int, int], Tuple[int, Color]] = {}
        for (x, y), color in points.items():
            cell = (row + y // 4, x // 2)
            mask = cells.get(cell, (0, color))[0]
            cells[cell] = (mask | _DOTS[x % 2][y % 4], color)
        for (cell_row, col), (mask, color) in cells.items():
            if (cell_row, col) not in self._cells:
                self.put(cell_row, col, chr(0x2800 + mask), foreground(color))

    def lines(self) -> List[str]:
        result = []
        for row in range(self.height):
            out, current = '', ''
            for col in range(self.width):
                ch, style = self._cells.get((row, col), (' ', ''))
                if style != current:
                    out += Colors.RESET + style
                    current = style
                out += ch
            result.append(out + Colors.RESET)
        return result


def write_over(line: str, col: int, text: str) -> str:
    """Put text on a rendered line. Moves the cursor, as a line with color codes cannot be sliced."""
    return f'{line}\r\033[{col}C{text}{Colors.RESET}'
