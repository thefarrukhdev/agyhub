"""The preview column: how a conversation ended."""

from typing import List, Sequence, Tuple

from agyhub.i18n.manager import _t
from agyhub.ui.colors import Colors
from agyhub.ui.text import fit, wrap

_INDENT = 2
# Keeps one long answer from pushing the question it belongs to off the panel
_MAX_USER_LINES, _MAX_ANSWER_LINES = 3, 7

_MIN_TITLE_W = 30
_MIN_PREVIEW_W, _MAX_PREVIEW_W = 44, 90


def preview_width(columns: int, left_w: int) -> int:
    """Width of the preview next to `left_w` columns and a title, 0 if the terminal is too narrow."""
    width = min(_MAX_PREVIEW_W, (columns - left_w) * 55 // 100)
    return width if width >= _MIN_PREVIEW_W and columns - left_w - width - 4 >= _MIN_TITLE_W else 0


def conversation_lines(facts: Sequence[str], messages: Sequence[Sequence[str]], assistant: Tuple[str, str],
                       width: int, height: int) -> List[str]:
    """
    Exactly `height` lines, each `width` columns wide: `facts` first, then the latest messages that fit.
    Messages are (role, text), oldest first; `assistant` is the (name, color) shown for roles other than 'user'.
    """
    lines = [f"{Colors.DIM}{fit('  '.join(facts), width)}{Colors.RESET}", ' ' * width]

    room = height - len(lines)
    blocks: List[List[str]] = []
    for role, text in reversed(messages):
        # A speaker line and at least one line of text
        if room < 2:
            break
        is_user = role == 'user'
        speaker, color = (_t('claude_you'), Colors.CYAN) if is_user else assistant
        body = wrap(text, width - _INDENT, min(_MAX_USER_LINES if is_user else _MAX_ANSWER_LINES, room - 1))
        block = [f'{color}{fit(speaker, width)}{Colors.RESET}']
        block += [' ' * _INDENT + fit(line, width - _INDENT) for line in body]
        blocks.insert(0, block)
        room -= len(block)
    for block in blocks:
        lines += block

    lines = lines[:height]
    return lines + [' ' * width] * (height - len(lines))
