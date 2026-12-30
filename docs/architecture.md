# Architecture & How On-Demand Streaming Works

## 1. Windows Drive for Desktop vs. `gdrive-linux`

On Windows, Google Drive for Desktop ("Stream files" mode) creates lightweight filesystem placeholders via Windows' Cloud Files filter (`cldflt.sys`), downloads byte ranges on demand into a bounded local cache, and evicts unused blocks automatically.

On Linux, `gdrive-linux` implements the same behavior in userspace using **`rclone mount` + FUSE 3 (`fuse3`)**:

1. **Metadata-Only Directory Listing:**
   Listing folders under `~/GoogleDrive` fetches only file/folder metadata (cached in memory for `--dir-cache-time 5m`, refreshed via `--poll-interval 1m`). Zero file contents are downloaded just by browsing.
2. **On-Demand Chunk Streaming (`--vfs-cache-mode full`):**
   When an application opens a file, `rclone` reads only the requested byte ranges from the Drive API into `~/.cache/rclone/vfs/<remote>/` and serves them seamlessly over `/dev/fuse`.
3. **Bounded Local Cache & Eviction:**
   `--vfs-cache-max-size` (default `10G`) and `--vfs-cache-max-age` (default `24h`) keep local disk usage strictly capped. Stale cached chunks are automatically evicted while remaining visible in `~/GoogleDrive`.
4. **Background Writes:**
   Saving or copying a file into `~/GoogleDrive` writes to the local VFS cache immediately (giving responsive app saves) and uploads asynchronously to Google Drive.
5. **Google Docs / Sheets / Slides:**
   Native Google Workspace files are exposed via `--drive-export-formats desktop,docx,xlsx,pptx`, creating clickable `.desktop` shortcuts that open the live collaborative document in your browser.

---

## 2. Systemd Lifecycle & Safety

`gdrive-linux` keeps configuration and execution cleanly separated:

- **App Config (`~/.config/gdrive-linux/config.json`):** Stores mount point, remote name, cache limits, and UI toggles.
- **rclone Credentials (`~/.config/rclone/rclone.conf`):** Managed through `rclone config create` / `rclone config update`. Existing remotes (such as an existing `[gdrive]` remote used by external scripts) are detected and left untouched.
- **Mount Runner (`/usr/bin/gdrive-linux-mount`):** Reads `config.json` at service start, creates the mount directory if missing, verifies the remote has a saved token, and `os.execvp`s `rclone mount` directly so `systemd` tracks the `rclone` PID with zero wrapper overhead.
- **Systemd User Unit (`~/.config/systemd/user/gdrive-linux.service`):**
  - `Type=simple`
  - `After=network-online.target graphical-session.target`
  - `ExecStopPost=-/usr/bin/fusermount3 -uz "<mount_point>"` to guarantee clean FUSE cleanup even after an unclean exit.
  - `Restart=on-failure` with `RestartSec=10`.

---

## 3. Codebase & `.deb` Package Layout

```text
gdrive-linux/
├── install.sh                       # Builds .deb and installs via apt-get
├── pyproject.toml                   # Python package metadata & entry points
├── scripts/build-deb.sh             # Stages and builds dist/gdrive-linux_*.deb
├── packaging/
│   ├── deb/control.in               # Debian control metadata & Depends
│   ├── desktop/gdrive-linux.desktop # Desktop launcher entry
│   └── icons/gdrive-linux.svg       # Application icon
├── src/gdrive_linux/
│   ├── __init__.py                  # Version & APP_ID / SERVICE_NAME constants
│   ├── config.py                    # AppConfig dataclass & XDG path helpers
│   ├── backend.py                   # rclone OAuth, systemd, cache, quota, bookmarks
│   ├── mount_runner.py              # ExecStart runner for systemd
│   ├── cli.py                       # Terminal CLI (`gdrive-linux`)
│   └── app.py                       # GTK 4 / Libadwaita Wizard & Control Panel
└── tests/
    └── test_gdrive_linux.py         # Isolated unit test suite
```

When packaged into `.deb`:
- Python modules install to `/usr/lib/gdrive-linux/gdrive_linux/`
- Wrapper executables install to `/usr/bin/gdrive-linux`, `/usr/bin/gdrive-linux-gui`, `/usr/bin/gdrive-linux-mount`
- Desktop entry and icon install to `/usr/share/applications/` and `/usr/share/icons/hicolor/scalable/apps/`
- `DEBIAN/control` declares `Depends: rclone, fuse3, python3 (>= 3.10), python3-gi, gir1.2-gtk-4.0, gir1.2-adw-1, systemd` so `apt` resolves and installs runtime prerequisites automatically.
