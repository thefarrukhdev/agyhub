# ChatOrbit

Find and resume your AI coding chats from the terminal. One install, two commands:

- **`agyhub`** for [Google Antigravity](https://antigravity.google): sessions, saved accounts, quotas and rule files.
- **`claudehub`** for [Claude Code](https://code.claude.com): sessions from every project in one table.

Search, tag, pin and preview past sessions without leaving the keyboard. Interface in English, Russian and Uzbek.

<img src="assets/agyhub.png" alt="agyhub: Antigravity sessions with a preview of the selected one" width="880"/>

## Features

- **Sessions**: browse every past session with its first prompt, see how the selected one ended, filter live with `s`, resume with `Enter`. Transcripts are parsed lazily, so the list stays fast with hundreds of sessions.
- **Tags and pins**: name important sessions (`t` / `--tag`) and keep them at the top (`p` / `--pin`).
- **Accounts**: save several Antigravity logins, switch or rotate between them, and check remaining quota on all of them (`c` / `--limits`). When a session hits a 429 `RESOURCE_EXHAUSTED`, agyhub can switch to an account with quota left and resume the conversation.
- **Claude Code**: a separate command, `claudehub`, lists [Claude Code](https://code.claude.com) sessions from every project in one table. Preview how each conversation ended, see which ones are open right now, search everything you typed, rename, tag, pin, and resume each one in the folder it started in. Transcripts are read-only; claudehub never edits or deletes them.
- **Rules**: view, install and sync the Gemini rule files in `~/.gemini/config/rules/` (`r` / `--rules`).
- **Languages**: `en`, `ru`, `uz`, detected from the OS or set with `--lang`.
- **Updates**: checks for a new version in the background; press `u` to update, in `agyhub` or `claudehub`.
- **Credentials**: stored in the OS keyring through [`keyring`](https://pypi.org/project/keyring/), with `secret-tool` / `security` fallbacks.

## Installation

Built for and tested on **Linux** (Python 3.8+). macOS should work but is not tested. Windows is not supported natively.

Install ChatOrbit directly from GitHub using `uv` (recommended) or `pipx`:

```bash
uv tool install --force --reinstall git+https://github.com/thefarrukhdev/chatorbit.git
```

The Python package is still called `agyhub`, the former name of this project. It installs three commands:
- `agyhub` — Interactive TUI for Sessions, Multi-Account Switching, Limits & AI Rules
- `claudehub` — Claude Code sessions from all projects
- `agy-oauth-manager` — Standalone headless OAuth account switcher & quotas checker

## Usage

### Interactive TUI Mode
Simply run:
```bash
agyhub
```
**Interactive Keybindings:**
- `[↑/↓]`: Navigate sessions / accounts / rules
- `[Enter]`: Resume selected session / switch account / toggle rule
- `[c]`: **Check limits and switch active account** (Displays limits across all saved accounts!)
- `[a]`: Open Accounts Manager view
- `[r]`: **Open AI Rules Manager view** (Toggle senior developer rules)
- `[Tab]`: Cycle views (**Chats** ➔ **Accounts** ➔ **Rules**)
- `[s]`: Live Search
- `[t]`: Tag selected session
- `[p]`: Pin/Unpin selected session
- `[n]`: Start a new session
- `[q]`: Quit

### CLI Commands
```bash
agyhub 5                      # Resume session #5 immediately
agyhub --accounts             # View all saved Antigravity accounts
agyhub --add-account          # Auto-detect and save current login
agyhub --limits               # Live rate limits across all accounts
agyhub --switch-account user@gmail.com # Switch active account
agyhub --rotate-account       # Quickly rotate to the next account
agyhub --auto-switch          # Switch to another account with remaining quota
agyhub --no-auto-switch 5     # Resume session #5 without live 429 auto-switching
agyhub --rules                # View status of Gemini AI rules
agyhub --install-rules        # Activate all senior AI rules into ~/.gemini/config/rules/
agyhub --lang uz              # Switch the UI to Uzbek permanently
agyhub -t "Backend" 3         # Assign the name "Backend" to session #3
agyhub --pin 3                # Pin session #3 to the top
agyhub -s "react"             # Search for "react" in your history
agyhub --clear-all            # Safely clear all history
```

### Claude Code sessions

<img src="assets/claudehub.png" alt="claudehub: Claude Code sessions from all projects with a preview" width="880"/>

```bash
claudehub                     # Interactive table: Enter resume, s search, r rename, t tag, p pin, q quit
claudehub 3                   # Resume session #3 in its own project folder
claudehub -s "vercel"         # Search titles, projects, tags and your messages
claudehub --name "Deploy" 3   # Rename session #3 (only in claudehub)
claudehub -t "work" 3         # Tag session #3
claudehub --pin 3             # Keep it on top
claudehub --list              # Print the table and exit
```

`●` marks a session that is open in a running Claude Code; claudehub asks before opening it a second time. The preview column needs a terminal at least 131 columns wide (106 in `agyhub`). When you leave Claude, you are back in the list.

Claude Code deletes old transcripts after 30 days by default. To keep them longer, set `"cleanupPeriodDays"` in `~/.claude/settings.json`.

claudehub is an unofficial tool, not affiliated with or endorsed by Anthropic. Claude and the Claude Code mascot belong to Anthropic.

## Layout

- `core/`: transcript parsing, session metadata, accounts and quota checks, rule files, configuration.
- `ui/`: table rendering for sessions, accounts and rules; ANSI colors.
- `i18n/`: translations with OS language detection.
- `cli.py`: argument parsing and the interactive event loop.

## Development

```bash
uv run --with pytest python -m pytest -q tests
uv run --no-project --with pyte --with pillow --with keyring python scripts/screenshots.py  # README images, from invented data
```

Issues and pull requests are welcome: [github.com/thefarrukhdev/chatorbit/issues](https://github.com/thefarrukhdev/chatorbit/issues).

## License

MIT
