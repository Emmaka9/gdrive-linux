"""Configuration management and XDG paths for gdrive-linux."""

from __future__ import annotations

import json
import os
from dataclasses import asdict, dataclass, field
from pathlib import Path


@dataclass
class AppConfig:
    """User configuration for the Google Drive virtual mount."""

    remote_name: str = "gdrive-linux"
    mount_point: str = "~/GoogleDrive"
    vfs_cache_mode: str = "full"
    vfs_cache_max_size: str = "10G"
    vfs_cache_min_free_space: str = ""
    vfs_cache_max_age: str = "24h"
    dir_cache_time: str = "5m"
    poll_interval: str = "1m"
    drive_export_formats: str = "desktop,docx,xlsx,pptx"
    vfs_refresh: bool = False
    rc_enabled: bool = False
    rc_socket_path: str = ""
    pinned_paths: list[str] = field(default_factory=list)
    autostart: bool = True
    nautilus_bookmark: bool = True
    setup_completed: bool = False
    auth_mode: str = "custom_oauth"

    def expanded_mount_point(self) -> Path:
        """Return the expanded absolute Path for the mount point."""
        return Path(os.path.expanduser(self.mount_point)).resolve()

    def resolved_rc_socket(self) -> Path | None:
        """Return the unix socket path for rclone --rc, or None if disabled."""
        if not self.rc_enabled:
            return None
        if self.rc_socket_path.strip():
            return Path(os.path.expanduser(self.rc_socket_path.strip()))
        runtime_dir = os.environ.get("XDG_RUNTIME_DIR")
        if runtime_dir:
            return Path(runtime_dir) / "gdrive-linux-rc.sock"
        return None


def get_xdg_config_home() -> Path:
    return Path(os.environ.get("XDG_CONFIG_HOME", os.path.expanduser("~/.config")))


def get_xdg_cache_home() -> Path:
    return Path(os.environ.get("XDG_CACHE_HOME", os.path.expanduser("~/.cache")))


def get_xdg_data_home() -> Path:
    return Path(os.environ.get("XDG_DATA_HOME", os.path.expanduser("~/.local/share")))


def get_config_dir() -> Path:
    return get_xdg_config_home() / "gdrive-linux"


def get_config_path() -> Path:
    return get_config_dir() / "config.json"


def get_rclone_conf_path() -> Path:
    env_conf = os.environ.get("RCLONE_CONFIG")
    if env_conf:
        return Path(env_conf)
    return get_xdg_config_home() / "rclone" / "rclone.conf"


def get_systemd_user_dir() -> Path:
    return get_xdg_config_home() / "systemd" / "user"


def get_systemd_unit_path() -> Path:
    return get_systemd_user_dir() / "gdrive-linux.service"


def get_bookmarks_path() -> Path:
    return get_xdg_config_home() / "gtk-3.0" / "bookmarks"


def load_config() -> AppConfig:
    """Load config from disk, returning defaults if missing or invalid."""
    path = get_config_path()
    if not path.is_file():
        return AppConfig()
    try:
        raw = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError):
        return AppConfig()
    defaults = asdict(AppConfig())
    filtered = {k: raw[k] for k in defaults if k in raw}
    return AppConfig(**filtered)


def save_config(cfg: AppConfig) -> Path:
    """Persist config to disk atomically."""
    path = get_config_path()
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_suffix(".json.tmp")
    tmp.write_text(json.dumps(asdict(cfg), indent=2) + "\n", encoding="utf-8")
    tmp.replace(path)
    return path
