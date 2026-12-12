"""
Regenerate the README screenshots from invented sessions, never from real ones:

    uv run --no-project --with pyte --with pillow --with keyring python scripts/screenshots.py [out_dir]

Runs both commands in a pseudo-terminal with a temporary home folder.
"""

import fcntl
import glob
import json
import os
import pty
import re
import select
import struct
import sys
import tempfile
import termios
import time
from pathlib import Path

import pyte
from PIL import Image, ImageDraw, ImageFont

REPO = Path(__file__).resolve().parent.parent
COLUMNS, ROWS = 160, 28
BACKGROUND, TEXT = '#0d1117', '#d5d9e0'
NAMED = {'black': '#111111', 'red': '#f7768e', 'green': '#9ece6a', 'brown': '#e0af68',
         'blue': '#7aa2f7', 'magenta': '#bb9af7', 'cyan': '#7dcfff', 'white': '#dddddd'}

# (hours ago, project, branch, title, messages)
CHATS = [
    (0.02, 'shop-api', 'main', 'Add rate limiting to the login endpoint', [
        ('user', 'the login endpoint needs a rate limit, 5 tries per minute per IP'),
        ('claude', 'Added a sliding-window limiter in `auth/limits.ts` and wired it into the login route. The sixth try '
                   'within a minute now gets a 429 with a Retry-After header. Tests cover the limit and the reset.'),
        ('user', 'nice, does it work behind the proxy?'),
        ('claude', 'It does now. The limiter used the socket address, which behind nginx is always the proxy. It reads '
                   'X-Forwarded-For only when the request comes from a trusted proxy, so clients cannot spoof it.')]),
    (1.2, 'shop-web', 'feat/checkout', 'Checkout form loses the address on refresh', [
        ('user', 'the address disappears when I refresh checkout'),
        ('claude', 'The form kept it in component state only. It is now saved per cart and restored on load.')]),
    (3, 'dotfiles', 'main', 'Hyprland workspace rules', [('user', 'open the browser on workspace 2'), ('claude', 'Done.')]),
    (5, 'shop-api', 'main', 'Slow orders query', [('user', 'orders page takes 4 seconds'), ('claude', 'It was missing an index.')]),
    (9, 'blog', 'main', 'RSS feed has broken links', [('user', 'fix rss links'), ('claude', 'Links are absolute now.')]),
    (26, 'shop-web', 'main', 'Move the icons to a sprite', [('user', 'make one svg sprite'), ('claude', 'Done.')]),
    (30, 'telegram-bot', 'main', 'Retry failed webhook deliveries', [('user', 'add retries'), ('claude', 'Added.')]),
    (50, 'shop-api', 'main', 'Upgrade to Node 24', [('user', 'upgrade node'), ('claude', 'Upgraded.')]),
    (75, 'blog', 'draft', 'Draft: how we cut build time in half', [('user', 'review my draft'), ('claude', 'Reviewed.')]),
    (100, 'dotfiles', 'main', 'Backup script for the home folder', [('user', 'write a backup script'), ('claude', 'Done.')]),
]


def fake_home(home: Path) -> None:
    now = time.time()
    for i, (hours, project, branch, title, messages) in enumerate(CHATS):
        cwd = home / 'code' / project
        cwd.mkdir(parents=True, exist_ok=True)
        stamp = (now - hours * 3600,) * 2

        folder = home / '.claude' / 'projects' / re.sub(r'[^A-Za-z0-9]', '-', str(cwd))
        folder.mkdir(parents=True, exist_ok=True)
        entries = [{'type': 'ai-title', 'aiTitle': title}] + [
            {'type': 'user' if role == 'user' else 'assistant', 'cwd': str(cwd), 'gitBranch': branch,
             'message': {'content': [{'type': 'text', 'text': text}]}} for role, text in messages]
        transcript = folder / f'demo-{i}.jsonl'
        transcript.write_text('\n'.join(map(json.dumps, entries)))
        os.utime(transcript, stamp)

        log = home / '.gemini/antigravity-cli/brain' / f'{i:x}3f9c2ab-demo' / '.system_generated/logs/transcript.jsonl'
        log.parent.mkdir(parents=True)
        log.write_text('\n'.join(json.dumps({
            'type': 'USER_INPUT' if role == 'user' else 'PLANNER_RESPONSE', 'content': text,
        }) for role, text in messages))
        os.utime(log, stamp)
    sessions = home / '.claude' / 'sessions'
    sessions.mkdir()
    (sessions / 'demo.json').write_text(json.dumps({'pid': os.getpid(), 'sessionId': 'demo-0'}))


def capture(module: str, home: Path, keys: bytes = b'') -> pyte.Screen:
    env = dict(os.environ, HOME=str(home), PYTHONPATH=str(REPO), TERM='xterm-256color', LANG='en_US.UTF-8',
               DBUS_SESSION_BUS_ADDRESS='unix:path=/nonexistent')  # keeps the real keyring out
    for name in ('CLAUDE_CONFIG_DIR', 'COLUMNS', 'LINES'):
        env.pop(name, None)
    pid, fd = pty.fork()
    if pid == 0:
        time.sleep(0.3)  # until the size below is set
        os.execvpe(sys.executable, [sys.executable, '-m', module], env)
    fcntl.ioctl(fd, termios.TIOCSWINSZ, struct.pack('HHHH', ROWS, COLUMNS, 0, 0))
    screen = pyte.Screen(COLUMNS, ROWS)
    stream = pyte.ByteStream(screen)

    def pump(seconds: float) -> None:
        end = time.time() + seconds
        while time.time() < end:
            if select.select([fd], [], [], 0.1)[0]:
                try:
                    # pyte does not know the "dim" attribute: show it as a color
                    stream.feed(os.read(fd, 65536).replace(b'\x1b[2m', b'\x1b[38;2;125;133;144m'))
                except OSError:
                    return

    pump(3)
    if keys:
        os.write(fd, keys)
        pump(1.5)
    os.kill(pid, 9)
    os.waitpid(pid, 0)
    return screen


def render(screen: pyte.Screen, path: Path, size: int = 20) -> None:
    width, height = round(size * 0.6), round(size * 1.32)
    regular = next(iter(sorted(glob.glob('/usr/share/fonts/**/JetBrainsMono*-Regular.ttf', recursive=True))), None)
    if not regular:
        sys.exit('JetBrains Mono is not installed')
    fonts = {False: ImageFont.truetype(regular, size),
             True: ImageFont.truetype(regular.replace('-Regular', '-Bold'), size)}

    def color(name: str, default: str) -> str:
        return default if name == 'default' else NAMED.get(name) or f'#{name}'

    margin = size
    image = Image.new('RGB', (screen.columns * width + 2 * margin, screen.lines * height + 2 * margin), BACKGROUND)
    draw = ImageDraw.Draw(image)
    for row in range(screen.lines):
        for col in range(screen.columns):
            cell = screen.buffer[row][col]
            x, y = margin + col * width, margin + row * height
            ink = color(cell.fg, TEXT)
            if cell.bg != 'default':
                draw.rectangle((x, y, x + width - 1, y + height - 1), fill=color(cell.bg, BACKGROUND))
            glyph = cell.data
            code = ord(glyph[0]) if glyph else 32
            # Terminals draw block, braille and pill glyphs themselves, without gaps between cells
            if glyph == '▀':
                draw.rectangle((x, y, x + width - 1, y + height // 2 - 1), fill=ink)
            elif 0x2581 <= code <= 0x2588:
                draw.rectangle((x, y + height - round(height * (code - 0x2580) / 8), x + width - 1, y + height - 1), fill=ink)
            elif 0x2800 <= code < 0x2900:
                for bit, (a, b) in enumerate(((0, 0), (0, 1), (0, 2), (1, 0), (1, 1), (1, 2), (0, 3), (1, 3))):
                    if (code - 0x2800) >> bit & 1:
                        px, py, r = x + width * (2 * a + 1) / 4, y + height * (2 * b + 1) / 8, size / 14
                        draw.ellipse((px - r, py - r, px + r, py + r), fill=ink)
            elif code in (0xE0B6, 0xE0B4):
                left = x if code == 0xE0B6 else x - width
                draw.pieslice((left, y, left + 2 * width - 1, y + height - 1), 90 if code == 0xE0B6 else 270,
                              270 if code == 0xE0B6 else 90, fill=ink)
            elif glyph.strip():
                draw.text((x, y + 1), glyph, font=fonts[bool(cell.bold)], fill=ink)
    image.save(path, optimize=True)


def main() -> None:
    out = Path(sys.argv[1]) if len(sys.argv) > 1 else REPO / 'assets'
    out.mkdir(parents=True, exist_ok=True)
    with tempfile.TemporaryDirectory() as tmp:
        home = Path(tmp)
        fake_home(home)
        render(capture('agyhub.cli', home), out / 'agyhub.png')
        render(capture('agyhub.claude_cli', home), out / 'claudehub.png')
        if len(sys.argv) > 1:
            render(capture('agyhub.cli', home, b'a'), out / 'agyhub-accounts.png')
            render(capture('agyhub.cli', home, b'r'), out / 'agyhub-rules.png')


if __name__ == '__main__':
    main()
