# CLI & Configuration Reference

## CLI Commands

### `gdrive-linux` / `gdrive-linux gui`
Launches the GTK 4 / Libadwaita desktop application.
- Opens the **Guided Setup Wizard** automatically if setup is incomplete or the configured remote lacks an OAuth token.
- Opens the **Control Panel Dashboard** once configured.

### `gdrive-linux doctor`
Checks host prerequisites and prints any existing `rclone` remotes:
- `rclone` binary & version
- `fusermount3` / `fusermount`
- `/dev/fuse` read/write permissions
- `systemctl --user` availability
- `nautilus` availability
- Existing `rclone` remotes

### `gdrive-linux setup [options]`
Runs the guided setup wizard interactively in the terminal. Optional flags allow scripting defaults:
- `--remote <name>` — rclone remote name (default: `gdrive-linux`)
- `--client-id <id>` — Google Cloud Desktop OAuth Client ID (`*.apps.googleusercontent.com`)
- `--client-secret <secret>` — Google Cloud OAuth Client Secret
- `--mount-point <path>` — Local mount directory (default: `~/GoogleDrive`)
- `--cache-size <size>` — Max VFS cache size, e.g. `10G`, `25G`

### `gdrive-linux status`
Prints remote authorization state, mount point, active mount status, `systemd --user` unit state, autostart flag, and local VFS cache size/file count.

### `gdrive-linux mount` / `gdrive-linux unmount`
Starts or stops `gdrive-linux.service` (and performs `fusermount3 -uz` cleanup on unmount if needed).

### `gdrive-linux quota`
Runs `rclone about <remote>: --json` and prints Used, Free, and Total Google Drive cloud storage.

### `gdrive-linux cache-clear [--remount]`
Safely unmounts Google Drive if mounted, deletes `~/.cache/rclone/vfs/<remote>` and `~/.cache/rclone/vfsMeta/<remote>`, and optionally remounts if `--remount` is passed.

### `gdrive-linux logs`
Displays the last 80 lines from `journalctl --user -u gdrive-linux.service`.

### `gdrive-linux web-shortcut`
Creates `~/.local/share/applications/gdrive-linux-web.desktop` opening `https://drive.google.com` as an app window in Google Chrome / Chromium (or default browser via `xdg-open`).

---

## Configuration Schema (`~/.config/gdrive-linux/config.json`)

```json
{
  "remote_name": "gdrive-linux",
  "mount_point": "~/GoogleDrive",
  "vfs_cache_mode": "full",
  "vfs_cache_max_size": "10G",
  "vfs_cache_max_age": "24h",
  "dir_cache_time": "5m",
  "poll_interval": "1m",
  "drive_export_formats": "desktop,docx,xlsx,pptx",
  "autostart": true,
  "nautilus_bookmark": true,
  "setup_completed": true,
  "auth_mode": "custom_oauth"
}
```

| Key | Default | Description |
| :--- | :--- | :--- |
| `remote_name` | `"gdrive-linux"` | Section name in `~/.config/rclone/rclone.conf` |
| `mount_point` | `"~/GoogleDrive"` | Local directory where Drive is mounted |
| `vfs_cache_mode` | `"full"` | `rclone` VFS cache mode (`full` recommended for POSIX app compatibility) |
| `vfs_cache_max_size` | `"10G"` | Upper cap on cached local file data (`5G`, `10G`, `25G`, `50G`, `100G`, etc.) |
| `vfs_cache_max_age` | `"24h"` | Max idle age before cached objects are evicted (`1h`, `24h`, `168h`, `720h`; `rclone` uses `h`/`m`/`s`) |
| `dir_cache_time` | `"5m"` | How long directory listings are cached before re-checking |
| `poll_interval` | `"1m"` | Interval for Drive change-notification polling |
| `drive_export_formats` | `"desktop,docx,xlsx,pptx"` | Preferred export/shortcut formats for Google Docs/Sheets/Slides |
| `autostart` | `true` | Enable `gdrive-linux.service` on login |
| `nautilus_bookmark` | `true` | Maintain `Google Drive` bookmark in `~/.config/gtk-3.0/bookmarks` |
| `setup_completed` | `false` | Whether the setup wizard has completed |
| `auth_mode` | `"custom_oauth"` | `"custom_oauth"` or `"rclone_default"` |

---

## Useful Manual `systemd` Commands

```bash
systemctl --user status gdrive-linux.service
systemctl --user restart gdrive-linux.service
journalctl --user -u gdrive-linux.service -f
```
