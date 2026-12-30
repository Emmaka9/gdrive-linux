# Google Drive for Linux (`gdrive-linux`)

[![Platform: Ubuntu / Debian](https://img.shields.io/badge/platform-Ubuntu%20%2F%20Debian-E95420)]()
[![License: MIT](https://img.shields.io/badge/license-MIT-blue.svg)](LICENSE)

**`gdrive-linux`** brings a **Google Drive for Desktop (Windows-style) experience** to Ubuntu and Debian Linux desktops—featuring **on-demand streaming** at `~/GoogleDrive`, a **bounded local cache** so your SSD never fills up, a **native GTK 4 / Libadwaita Guided Setup Wizard & Control Panel**, `systemd --user` auto-mounting, and Ubuntu Files (Nautilus) sidebar integration.

---

## Why This Exists

- Google does not release an official Google Drive for Desktop client for Linux.
- Recent GNOME / Ubuntu releases (`gnome-online-accounts >= 3.58`, `gvfs-backends >= 1.60`) disabled and removed the built-in Google Drive Files backend (`gvfsd-google`).
- `rclone mount` + `fuse3` already implements true on-demand virtual filesystem streaming on Linux, but configuring OAuth credentials, VFS cache caps, `systemd --user` services, and desktop integration manually is tedious.

`gdrive-linux` packages that entire workflow into a standard `.deb` application with a guided wizard and control panel.

---

## Key Features

- **On-Demand Streaming (Near-Zero Disk Footprint):** Browse terabytes of Google Drive files in Ubuntu Files (`nautilus`), editors, and terminals without downloading your whole Drive. Files stream on demand and evict automatically past your configured cache cap (`10G` / `24h` by default).
- **Guided Setup Wizard (GTK 4 + Libadwaita):**
  - Verifies prerequisites (`rclone`, `fuse3`, `/dev/fuse`, `systemd --user`).
  - Lists existing `rclone` remotes and defaults to a separate remote name (`gdrive-linux:`) so existing remotes (e.g., backup/upload scripts using `gdrive:`) are never overwritten.
  - Guides you through setting up your own Google Cloud Desktop OAuth Client ID (recommended for long-term speed and reliability) or rclone's shared OAuth client.
  - Handles browser OAuth sign-in and configures mount, cache, autostart, and sidebar bookmarks.
- **Control Panel Dashboard:** Mount/unmount toggle, **Open Folder**, **Google Drive Web** launcher + `.desktop` app shortcut creator, live local cache usage + **Clear Cache**, **Check Quota**, and `journalctl` log viewer.
- **Full CLI (`gdrive-linux`):** Manage setup, status, mount/unmount, quota, logs, and cache from any terminal.
- **Standard `.deb` Packaging:** Declares system dependencies (`rclone`, `fuse3`, `python3-gi`, `gir1.2-gtk-4.0`, `gir1.2-adw-1`, `systemd`) in `DEBIAN/control` so `apt` installs anything missing automatically.

---

## Installation

### Option A: Build & Install from Source (Recommended)

```bash
git clone https://github.com/emmaka9/gdrive-linux.git
cd gdrive-linux
./install.sh
```

`install.sh` builds `dist/gdrive-linux_1.0.1_all.deb` and installs it via `sudo apt-get install -y`, automatically installing any missing system dependencies (`rclone`, `fuse3`, GTK 4, Libadwaita).

### Option B: Build `.deb` Only

```bash
./scripts/build-deb.sh
sudo apt install ./dist/gdrive-linux_1.0.1_all.deb
```

### Launch

- **GUI:** Open **Google Drive for Linux** from your Ubuntu application launcher, or run:
  ```bash
  gdrive-linux-gui
  ```
- **CLI Wizard:**
  ```bash
  gdrive-linux setup
  ```

---

## CLI Reference

| Command | Description |
| :--- | :--- |
| `gdrive-linux` (or `gui`) | Launch the GTK 4 / Libadwaita Setup Wizard & Control Panel |
| `gdrive-linux doctor` | Check `rclone`, `fuse3`, `/dev/fuse`, `systemd --user`, and existing remotes |
| `gdrive-linux setup` | Run the guided interactive setup wizard in the terminal |
| `gdrive-linux status` | Show remote auth state, mount point, `systemd` state, and VFS cache usage |
| `gdrive-linux mount` | Mount Google Drive via `gdrive-linux.service` |
| `gdrive-linux unmount` | Stop `gdrive-linux.service` and unmount cleanly |
| `gdrive-linux quota` | Query cloud storage usage (`rclone about`) |
| `gdrive-linux cache-clear [--remount]` | Safely unmount, wipe local VFS cache, and optionally remount |
| `gdrive-linux logs` | Print recent `journalctl --user -u gdrive-linux.service` logs |
| `gdrive-linux web-shortcut` | Create a Chrome/browser app shortcut for `https://drive.google.com` |

See [CLI & Configuration Reference](docs/cli-and-configuration.md) for all flags and `config.json` options.

---

## Documentation

- [Google Cloud OAuth Setup Guide](docs/oauth-setup.md) — Step-by-step guide to creating your own free Desktop OAuth Client ID and avoiding `Error 401: invalid_client` / rate limits.
- [Architecture & How Streaming Works](docs/architecture.md) — How FUSE 3 + `rclone` VFS caching mimics Windows Drive for Desktop, `systemd --user` lifecycle, and `.deb` layout.
- [CLI & Configuration Reference](docs/cli-and-configuration.md) — Complete CLI flags, `config.json` schema, file paths, and diagnostics.

---

## File Locations

| Purpose | Path |
| :--- | :--- |
| App configuration | `~/.config/gdrive-linux/config.json` |
| `rclone` credentials | `~/.config/rclone/rclone.conf` (remote `gdrive-linux` by default) |
| `systemd --user` unit | `~/.config/systemd/user/gdrive-linux.service` |
| Local VFS cache | `~/.cache/rclone/vfs/<remote>/` & `vfsMeta/<remote>/` |
| Default mount folder | `~/GoogleDrive` |
| Nautilus bookmark | `~/.config/gtk-3.0/bookmarks` |
| Web app shortcut | `~/.local/share/applications/gdrive-linux-web.desktop` |

---

## Quick Troubleshooting

- **`Error 401: invalid_client` during Google Sign-In:**
  1. Ensure your Google Cloud OAuth Client ID is type **Desktop app** (not Web application).
  2. Verify the Client ID ends with `.apps.googleusercontent.com` with no leading/trailing spaces.
  3. Confirm the **OAuth consent screen** is saved and your Gmail address is listed under **Test users** (while the app is in *Testing* mode).
  4. See [docs/oauth-setup.md](docs/oauth-setup.md) for details.
- **Mount appears empty or disconnected after sleep:**
  Run `gdrive-linux mount` (or toggle **Mount** in the GUI) and check `gdrive-linux logs`.
- **Running tests:**
  ```bash
  python3 -m unittest discover -s tests -v
  ```

---

## License

MIT License — see [LICENSE](LICENSE).
