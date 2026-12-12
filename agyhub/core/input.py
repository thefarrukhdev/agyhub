import os
import select
import sys
import termios
import tty

# How long to wait after ESC to tell a lone Esc key from an arrow-key sequence
_ESC_TIMEOUT = 0.05


def read_key() -> str:
    """Read one character (UTF-8 aware) or one ANSI escape sequence from stdin."""
    fd = sys.stdin.fileno()
    old_settings = termios.tcgetattr(fd)
    try:
        # The default TCSAFLUSH would drop keys typed since the previous call
        tty.setcbreak(fd, termios.TCSADRAIN)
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
