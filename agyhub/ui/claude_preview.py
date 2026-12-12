"""The preview column of claudehub."""

from pathlib import Path
from typing import Dict, List

from agyhub.i18n.manager import _t
from agyhub.ui.claude_header import ORANGE
from agyhub.ui.preview import conversation_lines


def _short_path(cwd: str) -> str:
    home = str(Path.home())
    return '~' + cwd[len(home):] if cwd == home or cwd.startswith(home + '/') else cwd


def preview_lines(session: Dict, width: int, height: int) -> List[str]:
    facts = [_t('claude_message_count', n=session['messages'])]
    if session['branch'] and session['branch'] != 'HEAD':
        facts.append(session['branch'])
    facts.append(_short_path(session['cwd']))
    return conversation_lines(facts, session['preview'], ('Claude', ORANGE), width, height)
