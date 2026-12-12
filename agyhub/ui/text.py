import unicodedata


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
