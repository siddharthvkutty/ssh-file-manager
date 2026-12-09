<p align="center">
  <img src="assets/sshfm.svg" alt="" width="96">
</p>

<h1 align="center">SSH Files</h1>

<p align="center">A Dolphin-style file manager for your SSH hosts.<br>Open it, pick a server, drag files across.</p>

<p align="center">
  <img src="docs/browser.png" alt="SSH Files browsing a remote folder, with an upload in progress" width="860">
</p>

## Install

Linux, with Python 3.9 or newer, plus `curl` (or `wget`) and `tar`. The installer downloads the app itself and builds it in its own virtual environment, so nothing is installed system-wide and no clone of the repository is left behind.

Download `install.sh` from the [latest release](https://github.com/siddharthvkutty/ssh-file-manager/releases/latest), make it executable, and run it:

```sh
curl -fsSL -o install.sh https://github.com/siddharthvkutty/ssh-file-manager/releases/latest/download/install.sh
chmod +x install.sh
./install.sh
```

The `chmod +x` step is required. Downloaded files aren't executable until you give them permission.

Then open **SSH Files** from your application menu, or run `sshfm` in a terminal.

The installer uses fixed locations under your home directory:

| What | Where |
| --- | --- |
| App and virtual environment | `~/.local/share/sshfm/` |
| `sshfm` command | `~/.local/bin/sshfm` |
| Menu entry | `~/.local/share/applications/sshfm.desktop` |
| Icon | `~/.local/share/icons/hicolor/scalable/apps/sshfm.svg` |

If the app is already installed, `./install.sh` asks whether to uninstall it instead. To update, run it, answer `y` to remove the old version, then run it once more to download and install the latest. If an install fails partway, it removes what it created. Uninstalling never touches `~/.ssh`.

## Use

The app opens on a grid of your hosts. Click one to connect.

<p align="center">
  <img src="docs/hosts.png" alt="The host list, with a Places panel on the left" width="860">
</p>

Hosts come from `~/.ssh/config`: every `Host` entry without wildcards is listed, using its `HostName`, `Port`, `User`, `IdentityFile` and `ProxyCommand`. The **Places** panel on the left lists the same hosts, so you can switch servers without going back to the grid. **All Hosts** returns to it.

Once connected, the folder view works like Dolphin: folders first, sortable columns, a path bar you can type into, and back, forward and up buttons.

| Action | Shortcut |
| --- | --- |
| Back / Forward / Up | `Alt+←` / `Alt+→` / `Alt+↑` |
| Edit the path (`~` works) | `Ctrl+L` |
| Reload | `F5` |
| Upload files | `Ctrl+U` |
| Download selection | `Ctrl+D` |
| New folder | `F10` |
| Rename | `F2` |
| Delete | `Del` |
| Show hidden files | `Alt+.` |
| Show or hide Places | `F9` |

## Transfer

Drag files or whole folders from your desktop into the window to upload them to the current folder. To download, select what you want and press `Ctrl+D`, or double-click a file, then choose where it should go. Folders transfer recursively, and progress shows in the status bar. The app asks before it overwrites a file or deletes anything.

<p align="center">
  <img src="docs/menu.png" alt="The right-click menu with download, rename, delete, upload and new folder" width="860">
</p>

## Host keys

SSH Files only connects to servers it already knows. It reads `~/.ssh/known_hosts` and rejects a host whose key isn't there, rather than trusting it silently.

If you see *not found in known hosts*, connect once from a terminal and accept the prompt:

```sh
ssh my-host
```

Entries are stored per port. A key saved for `203.0.113.10` (port 22) doesn't cover `[203.0.113.10]:2222`, so a server you moved to another port needs one fresh connection too.

Authentication uses your `IdentityFile` entries, the default keys in `~/.ssh`, and ssh-agent. Passphrase-protected keys need to be loaded into the agent, because the app has no passphrase prompt.

## Features

- A host picker built from your existing SSH config, so there is nothing to set up
- Upload and download of files and folders, with drag and drop
- Rename, delete, new folder, hidden-file toggle
- Connections stay open, so switching between servers is instant
- Follows your KDE theme (Breeze style and icons) when Plasma's Qt integration is installed, and falls back to the standard Qt look otherwise
- Remote work runs off the UI thread, so a slow server doesn't freeze the window

## Not included

- No breadcrumb bar. The path bar is plain text.
- No drag-out to download, and no opening a remote file in place.
- No `Include` directives from `~/.ssh/config`.
- No passphrase prompt (see above).

## Development

Run from a checkout without installing:

```sh
python3 -m venv .venv
.venv/bin/pip install -r requirements.txt
.venv/bin/python sshfm.py
```

The app is a single file, `sshfm.py`, built on PySide6 and paramiko.

To regenerate the screenshots in `docs/`, which use made-up hosts and files:

```sh
QT_SCALE_FACTOR=2 QT_QPA_PLATFORM=offscreen .venv/bin/python docs/screenshots.py
```
