"""agyhub's list of Gemini rule files."""

from typing import Dict, List

from agyhub.i18n.manager import _t
from agyhub.ui.colors import Colors
from agyhub.ui.orbit_table import Cell, Column, print_orbit_table


def print_rules_table(rules: List[Dict], selected_idx: int) -> None:
    rows = []
    for rule in rules:
        active = rule.get('is_installed', False)
        style = Colors.GREEN + Colors.BOLD if active else ''
        rows.append((
            Cell(_t('rules_status_active') if active else _t('rules_status_inactive'), style or Colors.DIM),
            Cell(rule.get('name', rule.get('filename', '')), style),
            Cell(' '.join(rule.get('description', '').split()), Colors.DIM),
        ))
    print_orbit_table(
        _t('rules_title'), _t('rules_stats', active=sum(1 for r in rules if r.get('is_installed')), total=len(rules)),
        [Column(_t('rules_col_status'), 14), Column(_t('rules_col_name'), 28), Column(_t('rules_col_desc'))], rows,
        first_number=1, selected_idx=selected_idx, empty='No rules found. Press [u] to fetch from GitHub.',
    )
