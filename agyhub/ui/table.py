"""agyhub's list of Antigravity sessions."""

import re
from typing import Dict, List

from agyhub.core.session import read_preview
from agyhub.i18n.manager import _t
from agyhub.ui.colors import Colors
from agyhub.ui.orbit_table import Cell, Column, print_orbit_table
from agyhub.ui.preview import conversation_lines

_TAG = '\033[38;5;141m'


def _title_cell(session: Dict, search_query: str) -> Cell:
    tag = ' '.join(session['tag'].split()) if session.get('tag') else ''
    label = ('* ' if session.get('pinned') else '') + (f'[{tag}] ' if tag else '')
    words = re.compile(re.escape(search_query), re.IGNORECASE) if search_query else None

    def paint(text: str) -> str:
        head, rest = text[:len(label)], text[len(label):]
        if words:
            rest = words.sub(lambda m: f'{Colors.BOLD}{Colors.MAGENTA}{m.group(0)}{Colors.RESET}', rest)
        return f'{_TAG}{head}{Colors.RESET}{rest}'

    return Cell(label + ' '.join(session['prompt'].split()), paint=paint)


def print_beautiful_table(sessions: List[Dict], total_count: int, start_idx: int, page: int, total_pages: int,
                          search_query: str = '', selected_idx: int = -1) -> None:
    title = _t('title')
    if search_query:
        title += _t('search_suffix', query=search_query)
    stats = (_t('total_chats_page', count=total_count, page=page, total=total_pages) if total_pages > 0
             else _t('total_chats', count=total_count))

    def preview(width: int, height: int) -> List[str]:
        session = sessions[max(0, selected_idx)]
        return conversation_lines([session['id'][:8]], read_preview(session['path']), ('Antigravity', Colors.L5),
                                  width, height)

    print_orbit_table(
        title, stats,
        [Column(_t('col_time'), 14), Column(_t('col_preview'))],
        [(Cell(s['relative'], Colors.CYAN), _title_cell(s, search_query)) for s in sessions],
        first_number=start_idx + 1, selected_idx=selected_idx, empty=_t('claude_no_match'),
        preview_title=_t('claude_col_preview'), preview=preview,
    )
