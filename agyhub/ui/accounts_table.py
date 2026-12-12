"""agyhub's list of saved Antigravity accounts."""

from typing import List

from agyhub.ui.colors import Colors
from agyhub.ui.orbit_table import Cell, Column, print_orbit_table


def print_accounts_table(accounts: List[str], current_email: str, selected_idx: int) -> None:
    note = 'Auto-Switch on 429: Ready' if len(accounts) >= 2 else 'Auto-Switch: Add 2+ accounts'
    rows = []
    for email in accounts:
        active = email == current_email
        style = Colors.GREEN + Colors.BOLD if active else ''
        rows.append((Cell('ACTIVE' if active else 'Standby', style or Colors.DIM), Cell(email, style)))
    print_orbit_table(
        'Antigravity Account Switcher', f'Total Saved Accounts: {len(accounts)} | {note}',
        [Column('STATUS', 14), Column('ACCOUNT EMAIL')], rows,
        first_number=1, selected_idx=selected_idx,
        empty='No accounts saved. Press [a] or [s] to add/save current login.',
    )
