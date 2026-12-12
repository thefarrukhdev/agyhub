"""The preview column of claudehub: how the selected conversation ended."""

from pathlib import Path
from typing import Dict, List

from agyhub.i18n.manager import _t
from agyhub.ui.claude_header import ORANGE
from agyhub.ui.colors import Colors
from agyhub.ui.text import fit, wrap

_INDENT = 2
# Keeps one long answer from pushing the question it belongs to off the panel
_MAX_LINES = {'user': 3, 'claude': 7}


def _short_path(cwd: str) -> str:
    home = str(Path.home())
    return '~' + cwd[len(home):] if cwd == home or cwd.startswith(home + '/') else cwd


def preview_lines(session: Dict, width: int, height: int) -> List[str]:
    """Exactly `height` lines, each `width` columns wide: details first, then the latest messages that fit."""
    facts = [_t('claude_message_count', n=session['messages'])]
    if session['branch'] and session['branch'] != 'HEAD':
        facts.append(session['branch'])
    facts.append(_short_path(session['cwd']))
    lines = [f"{Colors.DIM}{fit('  '.join(facts), width)}{Colors.RESET}", ' ' * width]

    room = height - len(lines)
    blocks: List[List[str]] = []
    for role, text in reversed(session['preview']):
        speaker, color = (_t('claude_you'), Colors.CYAN) if role == 'user' else ('Claude', ORANGE)
        # A speaker line and at least one line of text
        if room < 2:
            break
        body = wrap(text, width - _INDENT, min(_MAX_LINES[role], room - 1))
        block = [f'{color}{fit(speaker, width)}{Colors.RESET}']
        block += [' ' * _INDENT + fit(line, width - _INDENT) for line in body]
        blocks.insert(0, block)
        room -= len(block)
    for block in blocks:
        lines += block

    lines = lines[:height]
    return lines + [' ' * width] * (height - len(lines))
