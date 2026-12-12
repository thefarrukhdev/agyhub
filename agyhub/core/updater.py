"""Background version check and self-update, shared by `agyhub` and `claudehub`."""

import re
import shutil
import subprocess
import sys
import threading
import time
import urllib.request
from typing import Optional, Tuple

from agyhub import VERSION
from agyhub.ui.colors import Colors

_VERSION_URL = 'https://raw.githubusercontent.com/thefarrukhdev/chatorbit/master/agyhub/__init__.py'
_REPO_URL = 'git+https://github.com/thefarrukhdev/chatorbit.git'


def _version_key(version: str) -> Tuple[int, ...]:
    return tuple(int(part) for part in re.findall(r'\d+', version))


def fetch_newer_version() -> Optional[str]:
    """The version on GitHub if it is newer than this one, else None. Never raises."""
    try:
        with urllib.request.urlopen(_VERSION_URL, timeout=3) as response:
            content = response.read(4096).decode('utf-8')
        match = re.search(r'^VERSION\s*=\s*["\'](\d+(?:\.\d+)*)["\']', content, re.MULTILINE)
        if match and _version_key(match.group(1)) > _version_key(VERSION):
            return match.group(1)
    except Exception:
        pass  # offline, blocked or rate limited: not worth bothering the user
    return None


class UpdateCheck:
    """`version` is set, and then `found`, once a newer version is known to exist."""

    def __init__(self) -> None:
        self.version: Optional[str] = None
        self.found = threading.Event()

    def start(self) -> 'UpdateCheck':
        threading.Thread(target=self._run, daemon=True).start()
        return self

    def _run(self) -> None:
        self.version = fetch_newer_version()
        if self.version:
            self.found.set()


def perform_update() -> None:
    """Reinstall from GitHub with the tool that installed us. Exits the process on success."""
    print(f"\n{Colors.CYAN}Downloading and updating AgyHub...{Colors.RESET}")
    sys.stdout.flush()

    # Determine the best package manager based on installation environment
    if "pipx" in sys.prefix and shutil.which("pipx"):
        cmd = ["pipx", "install", _REPO_URL, "--force"]
    elif shutil.which("uv"):
        cmd = ["uv", "tool", "install", "--force", "--reinstall", _REPO_URL]
    elif shutil.which("pipx"):
        cmd = ["pipx", "install", _REPO_URL, "--force"]
    else:
        cmd = [sys.executable, "-m", "pip", "install", "-U", "--force-reinstall", "--no-cache-dir", _REPO_URL]

    try:
        if subprocess.run(cmd).returncode == 0:
            print(f"\n{Colors.GREEN}✅ Successfully updated to the latest version! Please restart.{Colors.RESET}")
            sys.exit(0)
    except OSError as e:
        print(f"\n{Colors.RED}Automatic update failed: {e}{Colors.RESET}")

    print(f"\n{Colors.YELLOW}Please update manually by running one of the following:{Colors.RESET}")
    if shutil.which("pipx"):
        print(f"  {Colors.BOLD}pipx install {_REPO_URL} --force{Colors.RESET}")
    if shutil.which("uv"):
        print(f"  {Colors.BOLD}uv tool install --force --reinstall {_REPO_URL}{Colors.RESET}")
    print(f"  {Colors.BOLD}pip install -U --force-reinstall {_REPO_URL}{Colors.RESET}")
    time.sleep(3)
