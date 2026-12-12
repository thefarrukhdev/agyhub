"""`claudehub`: Claude Code sessions from every project in one table."""

import argparse
import sys

from agyhub.i18n.manager import _t, load_language
from agyhub.ui.claude_view import run_claude_command, run_claude_view
from agyhub.ui.colors import Colors


def main() -> None:
    lang_parser = argparse.ArgumentParser(add_help=False)
    lang_parser.add_argument('--lang')
    load_language(lang_parser.parse_known_args()[0].lang)

    parser = argparse.ArgumentParser(prog='claudehub', description=_t('claude_arg_desc'))
    parser.add_argument('select', nargs='?', help=_t('arg_select'))
    parser.add_argument('-n', '--number', type=int, default=15, help=_t('arg_num'))
    parser.add_argument('-p', '--page', type=int, default=1, help=_t('arg_page'))
    parser.add_argument('-s', '--search', default='', help=_t('arg_search'))
    parser.add_argument('--name', help=_t('claude_arg_name'))
    parser.add_argument('-t', '--tag', help=_t('arg_tag'))
    parser.add_argument('--untag', action='store_true', help=_t('arg_untag'))
    parser.add_argument('--pin', action='store_true', help=_t('arg_pin'))
    parser.add_argument('--unpin', action='store_true', help=_t('arg_unpin'))
    parser.add_argument('--list', action='store_true', help=_t('claude_arg_list'))
    parser.add_argument('--lang', choices=['en', 'ru', 'uz'], help=_t('arg_lang'))
    args = parser.parse_args()

    if not args.select and (args.name is not None or args.tag is not None or args.untag or args.pin or args.unpin):
        parser.error(_t('claude_select_required'))

    interactive = sys.stdin.isatty() and sys.stdout.isatty()
    if args.select or args.list or not interactive:
        sys.exit(run_claude_command(args))

    try:
        run_claude_view(limit=args.number, search=args.search)
    except (KeyboardInterrupt, EOFError):
        print(f"\n{Colors.DIM}{_t('cancelled')}{Colors.RESET}")


if __name__ == '__main__':
    main()
