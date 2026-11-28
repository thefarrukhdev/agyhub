<div align="center">

# 🚀 AgyHub 
### The Ultimate Antigravity Session & Account Manager

A fast, lightweight Terminal User Interface (TUI) to view, manage, and seamlessly resume [Google Antigravity (AGY)](https://github.com/google/antigravity) CLI sessions, complete with native Multi-Account OAuth switching and live limits checking!

<img src="assets/screenshot.png" alt="AgyHub Screenshot" width="800"/>

[![UI Preview](https://img.shields.io/badge/UI-Beautiful_Box_Drawing-cyan)](#)
[![Python](https://img.shields.io/badge/Python-3.8%2B-blue)](#)
[![Cross-Platform Keyring](https://img.shields.io/badge/Keyring-Linux%20%7C%20macOS%20%7C%20Windows-brightgreen)](#)
[![License](https://img.shields.io/badge/License-MIT-purple)](#)

[Features](#-features) • [Installation](#-installation) • [Usage](#-usage) • [Architecture](#-architecture)

</div>

---

## ✨ Features

- **🔐 Multi-Account, Live Auto-Switch & Limits Checker**: Syncs multiple Antigravity IDE and CLI accounts seamlessly. Press `c` to check quotas across all your emails, and when a session hits a 429 quota limit (`RESOURCE_EXHAUSTED`), AgyHub automatically switches to an account with remaining quota and resumes the conversation!
- **🧠 Built-in Senior AI Rules Manager**: Seamlessly manages and activates elite Antigravity/Gemini AI rules (`senior-developer`, `cli-permissions`, `security-and-secrets`). Press `r` in the TUI to toggle or use `--rules` / `--install-rules` to elevate your AI agent to an autonomous, senior-level software engineer!
- **🌍 Multilingual (i18n)**: Fully supports English (`en`), Russian (`ru`), and Uzbek (`uz`). Auto-detects your system language or can be set manually via `--lang`.
- **🎨 Stunning Interactive UI**: Beautiful box-drawn terminal tables with modern ANSI colors, complete with **Live Keyboard Navigation**! Use arrow keys `↑/↓` to select, `Enter` to resume, `s` for live filtering, `t` to tag, and `p` to pin right from the UI.
- **⚡ Lightweight & Cross-Platform**: Minimal footprint (`keyring` for Linux/macOS/Windows OS keyring support plus native `secret-tool`/`security` fallbacks). Extremely portable.
- **🚀 Lightning Fast**: Optimized lazy-parsing of massive `.jsonl` transcript logs. It reads only what's necessary, making it blazing fast even with hundreds of sessions.
- **🏷️ Tagging & 📌 Pinning**: Give custom names to your important sessions (`--tag` or `t`) and pin them to the top of the list (`--pin` or `p`).
- **🔍 Live Search**: Type `s` in the UI to instantly filter past sessions in real-time as you type, or use `--search` from the CLI.
- **🔄 Auto-Updater**: AgyHub will automatically check for new releases in the background and let you update seamlessly with a single keypress (`u`)!

## 📦 Installation

Install AgyHub directly from GitHub using `uv` (recommended) or `pipx`:

```bash
uv tool install --force --reinstall git+https://github.com/thefarrukhdev/agyhub.git
```

Installing the package automatically sets up everything needed across Linux, macOS, and Windows:
- `agyhub` — Interactive TUI for Sessions, Multi-Account Switching, Limits & AI Rules
- `agy-oauth-manager` — Standalone headless OAuth account switcher & quotas checker

## 🛠️ Usage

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

## ⚙️ Architecture

AgyHub follows strict **SOLID** and **DRY** principles, modularized into a professional package structure:
- `core/` — Handles lazy file I/O, state management, accounts/limits tracking, and configuration.
- `ui/` — Terminal rendering, dynamic grid alignment, accounts table, and ANSI coloring.
- `i18n/` — Zero-dependency robust translation system with automatic OS language fallback.
- `cli.py` — The core event loop, live search, and CLI argument parsing.

## 🤝 Contributing
Contributions, issues, and feature requests are welcome! Feel free to check the [issues page](https://github.com/thefarrukhdev/agyhub/issues).

## 📜 License

MIT License. Do whatever you want with it! Built for the developer community.
