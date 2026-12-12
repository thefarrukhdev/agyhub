import unicodedata
from typing import List


def _char_width(ch: str) -> int:
    if unicodedata.combining(ch):
        return 0
    return 2 if unicodedata.east_asian_width(ch) in 'WF' else 1


def fit(text: str, width: int) -> str:
    """Truncate or pad text to exactly `width` terminal columns."""
    if sum(map(_char_width, text)) <= width:
        return text + ' ' * (width - sum(map(_char_width, text)))
    out, used = '', 0
    for ch in text:
        if used + _char_width(ch) > width - 1:
            break
        out += ch
        used += _char_width(ch)
    return out + '…' + ' ' * (width - 1 - used)


def wrap(text: str, width: int, max_lines: int) -> List[str]:
    """Wrap at spaces to `width` terminal columns; the last allowed line ends in '…' if text is left over."""
    lines: List[str] = []
    line, used = '', 0
    for word in text.split():
        size = sum(map(_char_width, word))
        if line and used + 1 + size <= width:
            line, used = f'{line} {word}', used + 1 + size
            continue
        if line:
            lines.append(line)
            line, used = '', 0
        if len(lines) >= max_lines:
            break
        for ch in word:  # longer than a whole line: a URL or a path
            if used + _char_width(ch) > width:
                lines.append(line)
                line, used = '', 0
            line += ch
            used += _char_width(ch)
    else:
        if line:
            lines.append(line)
        if len(lines) <= max_lines:
            return lines
    lines = lines[:max_lines]
    if lines:
        # fit() makes room for the '…' if the line is already full
        lines[-1] = fit(lines[-1] + '…', width).rstrip()
    return lines
