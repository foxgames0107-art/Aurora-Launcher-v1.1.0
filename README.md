# Aurora Launcher

[Русская версия](README.ru.md)

A glassy game launcher for Windows (Python + Qt). Steam, Epic Games, GOG, Battle.net, Discord and your own shortcuts in one library,
with an **in-game overlay** (like NVIDIA's) that has a media player, timer, reminders, notes, pinnable widgets and **your own Python scripts per game**.

## Install
**Installer:** download `AuroraLauncher-Setup-*.exe` from [Releases](../../releases) (per-user install, no admin rights needed).
Windows SmartScreen may warn about an unsigned file: *More info → Run anyway*.

**From source:**
```bat
start.bat            :: installs PySide6 (and optional winsdk) and starts the launcher without a console
start-debug.bat      :: same, with a console (use it if something does not start)
```
or `pip install -r requirements.txt` and `python launcher.py`.

## Features
- **Library:** Steam (instant list), Epic (`.item` manifests), GOG, Battle.net, Discord, desktop and Start-menu shortcuts. Cache in `%TEMP%\AuroraLauncher`, background refresh, cached covers.
- **Launch through the store:** Steam/Epic games start via their own launcher (Fortnite and similar refuse to start from the `.exe`). A manually added game from a Steam/Epic folder is detected automatically.
- Store icons, change a game's source (Steam → Torrent, …), rename, "Add game", drag & drop files.
- **Overlay** (`Alt+A` by default, change it in the overlay ⚙; the Fn key is invisible to Windows). Works on the desktop and over borderless/windowed games:
  - **Player** for YouTube in any browser, Yandex Music, Spotify: track, progress, source picker (▾). Works without extra packages through built-in PowerShell; `pip install winsdk` adds cover art and seeking.
  - Timer / stopwatch, reminders (added by you, pop up over the game), per-game notes, session time, CPU/RAM, screenshots, break reminder.
  - **Pinning:** 📌 turns the player, timer, reminders, notes or system stats into a draggable always-on-top widget (position is remembered).
- **Game scripts** (Scripts tab, or ⚙ on a card → "Scripts…"): your own `.py` files, auto-start with the game; with no game selected the tab manages global scripts. See `examples/` and the API description at the top of `scripting.py`.
  > Scripts send keyboard and mouse input. In games with anti-cheat (Fortnite/EAC, Valorant, …) this can get you banned. Use them only where it is allowed.
- **English / Russian UI** (button next to the window controls, or overlay ⚙), system tray icon, `--minimized` for autostart.

## Build the installer
```bat
build-installer.bat 1.0.0    :: needs Inno Setup 6 (winget install JRSoftware.InnoSetup)
```
Result: `installer_out\AuroraLauncher-Setup-1.0.0.exe` (asks for language, install folder/drive, creates a desktop shortcut).
On GitHub the installer is built automatically: `git tag v1.0.0 && git push --tags` → the file appears in Releases (`.github/workflows/build.yml`).

## Troubleshooting
- Logs: `%TEMP%\AuroraLauncher\launcher.log` and `overlay.log` (overlay ⚙ → "Open overlay log").
- Games not found? Press **Ctrl+D** in the launcher (Diagnostics): it shows which Steam/Epic folders it sees. Also `python diag.py`.

## Terms, license, trademarks
See [TERMS.txt](TERMS.txt) (English + Russian) and [LICENSE](LICENSE) (MIT). The project is not affiliated with Valve, Epic Games, GOG, Blizzard, Discord, Microsoft, Google, Spotify, Yandex or BitTorrent;
their names and logos (`assets/icons`) belong to their owners and only mark the source of a game or app.
