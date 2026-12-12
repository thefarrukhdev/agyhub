"""Turning transcript text into plain text that is safe to print."""

import re

_ANSI_RE = re.compile(r'\x1b(?:\[[0-?]*[ -/]*[@-~]|\][^\x07\x1b]*(?:\x07|\x1b\\)|.)', re.DOTALL)
# Markdown that only adds noise once a reply is squeezed into a few plain lines
_MARKDOWN = tuple((re.compile(pattern, re.MULTILINE), replacement) for pattern, replacement in (
    (r'^\s*```.*$', ''),
    (r'^\s*\|?[\s:|-]*-{3}[\s:|-]*$', ''),  # table separators and horizontal rules
    (r'^\s*\|(.*)\|\s*$', r'\1'),
    (r'^\s*#{1,6}\s+', ''),
    (r'^\s*[-*]\s+', '• '),
    (r'!?\[([^\]\n]*)\]\([^)\s]*\)', r'\1'),
    (r'\*\*|`', ''),
))


def clean_text(text: str) -> str:
    """Collapse whitespace and drop escape/control characters that could corrupt the terminal."""
    collapsed = ' '.join(_ANSI_RE.sub('', text).split())
    return ''.join(ch for ch in collapsed if ch.isprintable())


def strip_markdown(text: str) -> str:
    for pattern, replacement in _MARKDOWN:
        text = pattern.sub(replacement, text)
    return text
