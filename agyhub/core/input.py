import os
import select
import sys
import termios
import threading
import time
import tty
from typing import Optional

# How long to wait after ESC to tell a lone Esc key from an arrow-key sequence
_ESC_TIMEOUT = 0.05
# `wake` is polled for this long, then the wait for a key blocks without using the CPU
_WAKE_WINDOW = 6.0
_WAKE_POLL = 0.1


def _woken(fd: int, wake: threading.Event) -> bool:
    """Wait until a key is ready (False) or `wake` is set first (True)."""
    deadline = time.monotonic() + _WAKE_WINDOW
    while time.monotonic() < deadline:
        if select.select([fd], [], [], _WAKE_POLL)[0]:
            return False
        if wake.is_set():
            return True
    return False


def read_key(wake: Optional[threading.Event] = None) -> str:
    """
    Read one character (UTF-8 aware) or one ANSI escape sequence from stdin.
    Returns '' if `wake` is set before a key is pressed, so the caller can redraw.
    """
    fd = sys.stdin.fileno()
    old_settings = termios.tcgetattr(fd)
    try:
        # The default TCSAFLUSH would drop keys typed since the previous call
        tty.setcbreak(fd, termios.TCSADRAIN)
        if wake is not None and _woken(fd, wake):
            return ''
        # os.read() instead of sys.stdin.read(): the latter buffers the rest of an
        # escape sequence, which would make select() report that nothing follows.
        data = os.read(fd, 1)
        if not data:
            raise EOFError
        if data == b'\x1b':
            if select.select([fd], [], [], _ESC_TIMEOUT)[0]:
                data += os.read(fd, 16)
        elif data[0] >= 0xC0:
            extra = 1 if data[0] < 0xE0 else 2 if data[0] < 0xF0 else 3
            while extra > 0:
                chunk = os.read(fd, extra)
                if not chunk:
                    break
                data += chunk
                extra -= len(chunk)
    finally:
        termios.tcsetattr(fd, termios.TCSADRAIN, old_settings)
    return data.decode('utf-8', errors='replace')
