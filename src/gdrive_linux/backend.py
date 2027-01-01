"""Core backend operations: rclone OAuth, systemd user mount, cache, and desktop integration."""

from __future__ import annotations

import configparser
import json
import os
import re
import shutil
import subprocess
import sys
import urllib.parse
from dataclasses import dataclass
from pathlib import Path
from typing import Callable

from gdrive_linux import SERVICE_NAME
from gdrive_linux.config import (
    AppConfig,
    get_bookmarks_path,
    get_rclone_conf_path,
    get_systemd_unit_path,
    get_xdg_cache_home,
    get_xdg_data_home,
)

AUTH_URL_RE = re.compile(r"(https?://127\.0\.0\.1:\d+/auth\S*)")
REMOTE_NAME_RE = re.compile(r"^[A-Za-z0-9_.-]+$")


@dataclass
class SystemCheck:
    """Result of checking local system prerequisites."""

    rclone_path: str | None
    rclone_version: str | None
    fusermount_path: str | None
    fuse_device_rw: bool
    systemctl_user_ok: bool
    nautilus_path: str | None
    existing_remotes: list[str]

    @property
    def ready(self) -> bool:
        return bool(
            self.rclone_path
            and self.fusermount_path
            and self.fuse_device_rw
            and self.systemctl_user_ok
        )


@dataclass
class RemoteInfo:
    """Safe metadata summary for an rclone remote (no raw secrets)."""

    name: str
    exists: bool
    remote_type: str = ""
    scope: str = ""
    has_client_id: bool = False
    has_token: bool = False


@dataclass
class MountStatus:
    """Current mount and systemd service status."""

    mounted: bool
    service_active: str
    autostart_enabled: bool
    mount_point: Path


@dataclass
class CacheStats:
    """Local VFS cache disk usage summary."""

    bytes_used: int
    file_count: int
    cache_dirs: list[Path]


def format_bytes(num_bytes: int) -> str:
    """Format byte counts into human-readable units."""
    value = float(max(0, num_bytes))
    for unit in ("B", "KiB", "MiB", "GiB", "TiB"):
        if value < 1024.0 or unit == "TiB":
            return f"{value:.1f} {unit}" if unit != "B" else f"{int(value)} B"
        value /= 1024.0
    return f"{num_bytes} B"


def validate_remote_name(name: str) -> str:
    """Validate and normalize an rclone remote name (without trailing colon)."""
    cleaned = name.strip().rstrip(":")
    if not cleaned or not REMOTE_NAME_RE.match(cleaned):
        raise ValueError(
            "Remote name must contain only letters, numbers, '.', '-', or '_'."
        )
    return cleaned


def validate_oauth_client(client_id: str, client_secret: str) -> tuple[str, str]:
    """Validate custom Google Cloud OAuth Client ID and Secret formatting."""
    cid = client_id.strip()
    csec = client_secret.strip()
    if not cid or not csec:
        raise ValueError("Both Client ID and Client Secret are required for Custom OAuth.")
    if not cid.endswith(".apps.googleusercontent.com"):
        raise ValueError(
            "Google OAuth Client ID should end with '.apps.googleusercontent.com'."
        )
    return cid, csec


def normalize_rclone_duration(value: str) -> str:
    """Convert day-suffixed durations (e.g. '7d') to hours ('168h') for rclone 1.60+."""
    cleaned = value.strip()
    match = re.fullmatch(r"(\d+)d", cleaned, flags=re.IGNORECASE)
    if match:
        return f"{int(match.group(1)) * 24}h"
    return cleaned


def list_rclone_remotes() -> list[str]:
    """Return configured rclone remote names (without trailing colons)."""
    if not shutil.which("rclone"):
        return []
    proc = subprocess.run(
        ["rclone", "listremotes"],
        capture_output=True,
        text=True,
        check=False,
    )
    if proc.returncode != 0:
        return []
    return [line.strip().rstrip(":") for line in proc.stdout.splitlines() if line.strip()]


def get_remote_info(remote_name: str) -> RemoteInfo:
    """Inspect an rclone remote from rclone.conf without exposing secrets."""
    name = validate_remote_name(remote_name)
    conf_path = get_rclone_conf_path()
    if not conf_path.is_file():
        return RemoteInfo(name=name, exists=False)

    parser = configparser.RawConfigParser()
    try:
        parser.read(conf_path, encoding="utf-8")
    except (OSError, configparser.Error):
        return RemoteInfo(name=name, exists=False)

    if not parser.has_section(name):
        return RemoteInfo(name=name, exists=False)

    sec = parser[name]
    return RemoteInfo(
        name=name,
        exists=True,
        remote_type=sec.get("type", ""),
        scope=sec.get("scope", ""),
        has_client_id=bool(sec.get("client_id", "").strip()),
        has_token=bool(sec.get("token", "").strip()),
    )


def run_system_checks() -> SystemCheck:
    """Check runtime dependencies on this host."""
    rclone_path = shutil.which("rclone")
    rclone_version = None
    if rclone_path:
        proc = subprocess.run(
            ["rclone", "version"], capture_output=True, text=True, check=False
        )
        if proc.returncode == 0 and proc.stdout:
            rclone_version = proc.stdout.splitlines()[0].strip()

    fusermount_path = shutil.which("fusermount3") or shutil.which("fusermount")
    fuse_device_rw = os.path.exists("/dev/fuse") and os.access("/dev/fuse", os.R_OK | os.W_OK)

    systemctl_ok = False
    if shutil.which("systemctl"):
        proc = subprocess.run(
            ["systemctl", "--user", "show-environment"],
            capture_output=True,
            text=True,
            check=False,
        )
        systemctl_ok = proc.returncode == 0

    return SystemCheck(
        rclone_path=rclone_path,
        rclone_version=rclone_version,
        fusermount_path=fusermount_path,
        fuse_device_rw=fuse_device_rw,
        systemctl_user_ok=systemctl_ok,
        nautilus_path=shutil.which("nautilus"),
        existing_remotes=list_rclone_remotes(),
    )


class OAuthFlowHandle:
    """Handle for an in-progress rclone browser OAuth subprocess."""

    def __init__(self, process: subprocess.Popen[str], cleanup_on_cancel: bool, remote_name: str):
        self.process = process
        self.cleanup_on_cancel = cleanup_on_cancel
        self.remote_name = remote_name
        self.cancelled = False

    def cancel(self) -> None:
        """Terminate the pending OAuth process and clean up any partial remote."""
        self.cancelled = True
        if self.process.poll() is None:
            self.process.terminate()
            try:
                self.process.wait(timeout=3)
            except subprocess.TimeoutExpired:
                self.process.kill()
        if self.cleanup_on_cancel:
            subprocess.run(
                ["rclone", "config", "delete", self.remote_name],
                capture_output=True,
                text=True,
                check=False,
            )


def launch_oauth_flow(
    remote_name: str,
    client_id: str = "",
    client_secret: str = "",
) -> OAuthFlowHandle:
    """Start rclone browser OAuth for Google Drive and return a handle."""
    name = validate_remote_name(remote_name)
    info = get_remote_info(name)
    existed_with_token = info.exists and info.has_token

    if info.exists:
        cmd = ["rclone", "config", "update", name, "scope=drive"]
    else:
        cmd = ["rclone", "config", "create", name, "drive", "scope=drive"]

    cid = client_id.strip()
    csec = client_secret.strip()
    if cid and csec:
        cmd.extend([f"client_id={cid}", f"client_secret={csec}"])
    elif info.exists:
        cmd.extend(["client_id=", "client_secret="])

    proc = subprocess.Popen(
        cmd,
        stdout=subprocess.PIPE,
        stderr=subprocess.STDOUT,
        stdin=subprocess.DEVNULL,
        text=True,
        bufsize=1,
    )
    return OAuthFlowHandle(
        process=proc,
        cleanup_on_cancel=not existed_with_token,
        remote_name=name,
    )


def wait_oauth_flow(
    handle: OAuthFlowHandle,
    on_url: Callable[[str], None] | None = None,
    on_log: Callable[[str], None] | None = None,
) -> tuple[bool, str]:
    """Consume output from an OAuthFlowHandle until completion or error."""
    lines: list[str] = []
    assert handle.process.stdout is not None
    for raw_line in handle.process.stdout:
        line = raw_line.rstrip("\n")
        lines.append(line)
        if on_log:
            on_log(line)
        match = AUTH_URL_RE.search(line)
        if match and on_url:
            on_url(match.group(1))

    code = handle.process.wait()
    if handle.cancelled:
        return False, "Authorization cancelled."
    if code != 0:
        return False, "\n".join(lines[-8:]) or f"rclone exited with code {code}"

    info = get_remote_info(handle.remote_name)
    if not info.exists or not info.has_token:
        return False, "Authorization did not save a token."
    return True, "Authorized successfully."


def build_mount_command(cfg: AppConfig) -> list[str]:
    """Build the rclone mount argv list for the given configuration."""
    remote = validate_remote_name(cfg.remote_name)
    mount_point = cfg.expanded_mount_point()
    cmd = [
        "rclone",
        "mount",
        f"{remote}:",
        str(mount_point),
        "--vfs-cache-mode",
        cfg.vfs_cache_mode,
        "--vfs-cache-max-size",
        cfg.vfs_cache_max_size,
        "--vfs-cache-max-age",
        normalize_rclone_duration(cfg.vfs_cache_max_age),
        "--dir-cache-time",
        normalize_rclone_duration(cfg.dir_cache_time),
        "--poll-interval",
        normalize_rclone_duration(cfg.poll_interval),
        "--drive-export-formats",
        cfg.drive_export_formats,
    ]
    if cfg.vfs_cache_min_free_space.strip():
        cmd.extend(["--vfs-cache-min-free-space", cfg.vfs_cache_min_free_space.strip()])
    if cfg.vfs_refresh:
        cmd.append("--vfs-refresh")
    sock_path = cfg.resolved_rc_socket()
    if sock_path is not None:
        cmd.extend(["--rc", "--rc-addr", f"unix://{sock_path}", "--rc-no-auth"])
    return cmd


def _mount_runner_exec() -> tuple[str, str]:
    """Return (ExecStart line, optional PYTHONPATH Environment line)."""
    installed = shutil.which("gdrive-linux-mount")
    if installed:
        return installed, ""
    pkg_root = str(Path(__file__).resolve().parents[1])
    return f"{sys.executable} -m gdrive_linux.mount_runner", f"Environment=PYTHONPATH={pkg_root}\n"


def render_systemd_unit(cfg: AppConfig) -> str:
    """Render the systemd --user unit file contents."""
    exec_start, env_line = _mount_runner_exec()
    mount_point = str(cfg.expanded_mount_point())
    fusermount = shutil.which("fusermount3") or shutil.which("fusermount") or "/usr/bin/fusermount3"
    sock_path = cfg.resolved_rc_socket()
    sock_cleanup = f'ExecStartPre=-/bin/rm -f "{sock_path}"\n' if sock_path is not None else ""
    return (
        "[Unit]\n"
        "Description=Google Drive Virtual Filesystem (gdrive-linux)\n"
        "After=network-online.target graphical-session.target\n"
        "Wants=network-online.target\n\n"
        "[Service]\n"
        "Type=simple\n"
        f"{env_line}"
        f"ExecStartPre=/bin/mkdir -p \"{mount_point}\"\n"
        f"{sock_cleanup}"
        f"ExecStart={exec_start}\n"
        f"ExecStopPost=-{fusermount} -uz \"{mount_point}\"\n"
        "Restart=on-failure\n"
        "RestartSec=10\n\n"
        "[Install]\n"
        "WantedBy=default.target\n"
    )


def ensure_systemd_service(cfg: AppConfig) -> Path:
    """Write the systemd --user service file and reload systemd."""
    unit_path = get_systemd_unit_path()
    unit_path.parent.mkdir(parents=True, exist_ok=True)
    unit_path.write_text(render_systemd_unit(cfg), encoding="utf-8")
    subprocess.run(
        ["systemctl", "--user", "daemon-reload"],
        capture_output=True,
        text=True,
        check=False,
    )
    return unit_path


def set_autostart(cfg: AppConfig, enabled: bool) -> tuple[bool, str]:
    """Enable or disable systemd --user autostart for gdrive-linux."""
    ensure_systemd_service(cfg)
    action = "enable" if enabled else "disable"
    proc = subprocess.run(
        ["systemctl", "--user", action, SERVICE_NAME],
        capture_output=True,
        text=True,
        check=False,
    )
    if proc.returncode != 0:
        return False, (proc.stderr or proc.stdout).strip()
    return True, f"Autostart {action}d."


def is_mount_active(mount_point: Path) -> bool:
    """Check whether mount_point is currently mounted in /proc/mounts."""
    target = os.path.normpath(str(mount_point))
    try:
        mounts_text = Path("/proc/mounts").read_text(encoding="utf-8")
    except OSError:
        return os.path.ismount(target)

    for line in mounts_text.splitlines():
        parts = line.split()
        if len(parts) >= 2:
            mounted_dir = parts[1].replace("\\040", " ")
            if os.path.normpath(mounted_dir) == target:
                return True
    return False


def get_mount_status(cfg: AppConfig) -> MountStatus:
    """Return live mount, service, and autostart status."""
    mount_point = cfg.expanded_mount_point()
    mounted = is_mount_active(mount_point)

    active_proc = subprocess.run(
        ["systemctl", "--user", "is-active", SERVICE_NAME],
        capture_output=True,
        text=True,
        check=False,
    )
    service_active = active_proc.stdout.strip() or "inactive"

    enabled_proc = subprocess.run(
        ["systemctl", "--user", "is-enabled", SERVICE_NAME],
        capture_output=True,
        text=True,
        check=False,
    )
    autostart_enabled = enabled_proc.stdout.strip() == "enabled"

    return MountStatus(
        mounted=mounted,
        service_active=service_active,
        autostart_enabled=autostart_enabled,
        mount_point=mount_point,
    )


def mount_drive(cfg: AppConfig) -> tuple[bool, str]:
    """Mount Google Drive via systemd --user service."""
    info = get_remote_info(cfg.remote_name)
    if not info.exists or not info.has_token:
        return False, f"Remote '{cfg.remote_name}' is not authorized yet. Run Setup first."

    mount_point = cfg.expanded_mount_point()
    mount_point.mkdir(parents=True, exist_ok=True)
    ensure_systemd_service(cfg)

    if cfg.autostart:
        subprocess.run(
            ["systemctl", "--user", "enable", SERVICE_NAME],
            capture_output=True,
            text=True,
            check=False,
        )

    proc = subprocess.run(
        ["systemctl", "--user", "restart", SERVICE_NAME],
        capture_output=True,
        text=True,
        check=False,
    )
    if proc.returncode != 0:
        return False, (proc.stderr or proc.stdout).strip() or "Failed to start service."
    return True, f"Mount service started for {mount_point}."


def unmount_drive(cfg: AppConfig) -> tuple[bool, str]:
    """Stop the systemd mount service and unmount if still mounted."""
    proc = subprocess.run(
        ["systemctl", "--user", "stop", SERVICE_NAME],
        capture_output=True,
        text=True,
        check=False,
    )
    mount_point = cfg.expanded_mount_point()
    if is_mount_active(mount_point):
        fusermount = shutil.which("fusermount3") or shutil.which("fusermount")
        if fusermount:
            subprocess.run(
                [fusermount, "-uz", str(mount_point)],
                capture_output=True,
                text=True,
                check=False,
            )
    if proc.returncode != 0 and is_mount_active(mount_point):
        return False, (proc.stderr or proc.stdout).strip() or "Failed to unmount."
    return True, "Unmounted Google Drive."


def get_cache_stats(cfg: AppConfig) -> CacheStats:
    """Calculate VFS cache usage on disk for the configured remote."""
    remote = validate_remote_name(cfg.remote_name)
    cache_root = get_xdg_cache_home() / "rclone"
    dirs = [cache_root / "vfs" / remote, cache_root / "vfsMeta" / remote]
    total_bytes = 0
    file_count = 0
    for directory in dirs:
        if not directory.exists():
            continue
        for root, _, files in os.walk(directory):
            for fname in files:
                fpath = Path(root) / fname
                try:
                    total_bytes += fpath.stat().st_size
                    file_count += 1
                except OSError:
                    pass
    return CacheStats(bytes_used=total_bytes, file_count=file_count, cache_dirs=dirs)


def clear_cache(cfg: AppConfig, remount: bool = False) -> tuple[bool, str]:
    """Clear local VFS cache directories safely (unmounts first if active)."""
    was_mounted = get_mount_status(cfg).mounted
    if was_mounted:
        ok, msg = unmount_drive(cfg)
        if not ok:
            return False, f"Cannot clear cache while mounted: {msg}"

    stats = get_cache_stats(cfg)
    for directory in stats.cache_dirs:
        if directory.exists():
            shutil.rmtree(directory, ignore_errors=True)

    if was_mounted and remount:
        ok, msg = mount_drive(cfg)
        if not ok:
            return False, f"Cache cleared, but remount failed: {msg}"
    return True, f"Cleared {format_bytes(stats.bytes_used)} of local cache."


def sync_nautilus_bookmark(cfg: AppConfig, enabled: bool) -> Path:
    """Add or remove the Google Drive bookmark in GTK/Nautilus bookmarks."""
    bookmarks_file = get_bookmarks_path()
    bookmarks_file.parent.mkdir(parents=True, exist_ok=True)
    mount_uri = "file://" + urllib.parse.quote(str(cfg.expanded_mount_point()))
    entry = f"{mount_uri} Google Drive"

    existing: list[str] = []
    if bookmarks_file.is_file():
        existing = bookmarks_file.read_text(encoding="utf-8").splitlines()

    filtered = [
        line
        for line in existing
        if line.strip() and not line.startswith(f"{mount_uri} ") and line.strip() != mount_uri
    ]
    if enabled:
        filtered.append(entry)

    bookmarks_file.write_text("\n".join(filtered) + ("\n" if filtered else ""), encoding="utf-8")
    return bookmarks_file


def get_drive_quota(cfg: AppConfig) -> tuple[bool, str]:
    """Fetch cloud storage quota via `rclone about`."""
    remote = validate_remote_name(cfg.remote_name)
    proc = subprocess.run(
        ["rclone", "about", f"{remote}:", "--json"],
        capture_output=True,
        text=True,
        check=False,
        timeout=20,
    )
    if proc.returncode != 0:
        return False, (proc.stderr or proc.stdout).strip() or "Failed to query Drive quota."
    try:
        data = json.loads(proc.stdout)
    except json.JSONDecodeError:
        return False, "Unexpected output from rclone about."

    parts = []
    for key, label in (("used", "Used"), ("free", "Free"), ("total", "Total")):
        if isinstance(data.get(key), (int, float)):
            parts.append(f"{label}: {format_bytes(int(data[key]))}")
    return True, "  •  ".join(parts) if parts else "Quota information unavailable."


def get_service_logs(lines: int = 80) -> str:
    """Return recent journalctl logs for gdrive-linux.service."""
    if not shutil.which("journalctl"):
        return "journalctl is not available on this system."
    proc = subprocess.run(
        ["journalctl", "--user", "-u", SERVICE_NAME, "-n", str(lines), "--no-pager"],
        capture_output=True,
        text=True,
        check=False,
    )
    output = (proc.stdout or proc.stderr).strip()
    return output or "No log entries yet."


def install_web_app_shortcut() -> Path:
    """Install a desktop shortcut opening drive.google.com as an app window."""
    apps_dir = get_xdg_data_home() / "applications"
    apps_dir.mkdir(parents=True, exist_ok=True)
    desktop_path = apps_dir / "gdrive-linux-web.desktop"

    chrome = (
        shutil.which("google-chrome")
        or shutil.which("chromium")
        or shutil.which("chromium-browser")
        or shutil.which("brave-browser")
    )
    if chrome:
        exec_line = f"{chrome} --app=https://drive.google.com"
    else:
        exec_line = "xdg-open https://drive.google.com"

    desktop_path.write_text(
        "[Desktop Entry]\n"
        "Type=Application\n"
        "Name=Google Drive (Web)\n"
        "Comment=Open Google Drive in a dedicated browser window\n"
        f"Exec={exec_line}\n"
        "Icon=gdrive-linux\n"
        "Terminal=false\n"
        "Categories=Network;Utility;\n",
        encoding="utf-8",
    )
    return desktop_path


def check_health(cfg: AppConfig) -> tuple[bool, str]:
    """Verify remote auth, active mount, and optional RC responsiveness."""
    info = get_remote_info(cfg.remote_name)
    if not info.exists or not info.has_token:
        return False, f"Remote '{cfg.remote_name}' is not configured or missing token."
    status = get_mount_status(cfg)
    if not status.mounted:
        return False, f"Mount point '{status.mount_point}' is not active."

    remote = validate_remote_name(cfg.remote_name)
    about = subprocess.run(
        ["rclone", "about", f"{remote}:", "--json"],
        capture_output=True,
        text=True,
        check=False,
        timeout=15,
    )
    if about.returncode != 0:
        err = (about.stderr or about.stdout or "rclone about failed").strip()
        return False, f"Auth/API check failed: {err}"

    sock_path = cfg.resolved_rc_socket()
    if sock_path is not None and sock_path.exists():
        rc = subprocess.run(
            ["rclone", "rc", "--url", f"unix://{sock_path}", "core/pid"],
            capture_output=True,
            text=True,
            check=False,
            timeout=10,
        )
        if rc.returncode != 0:
            err = (rc.stderr or rc.stdout or "rc check failed").strip()
            return False, f"RC socket unresponsive: {err}"

    return True, f"Healthy: '{remote}:' mounted at {status.mount_point}"


def pin_paths(cfg: AppConfig, paths: list[str] | None = None) -> tuple[bool, str]:
    """Warm/refresh pinned paths in the VFS cache."""
    targets = paths if paths is not None else cfg.pinned_paths
    if not targets:
        return True, "No pinned paths configured."

    status = get_mount_status(cfg)
    if not status.mounted:
        return False, f"Mount point '{status.mount_point}' is not active."

    sock_path = cfg.resolved_rc_socket()
    if sock_path is not None and sock_path.exists():
        for rel in targets:
            clean = rel.strip().lstrip("/")
            args = ["rclone", "rc", "--url", f"unix://{sock_path}", "vfs/refresh", "recursive=true"]
            if clean:
                args.append(f"dir={clean}")
            res = subprocess.run(args, capture_output=True, text=True, check=False, timeout=60)
            if res.returncode != 0:
                err = (res.stderr or res.stdout or "vfs/refresh failed").strip()
                return False, f"Failed to pin '{rel}': {err}"
        return True, f"Refreshed {len(targets)} pinned path(s) via RC."

    mount_root = cfg.expanded_mount_point()
    for rel in targets:
        target = mount_root / rel.strip().lstrip("/")
        if target.is_dir():
            list(target.rglob("*"))
        elif target.is_file():
            with target.open("rb") as fh:
                while fh.read(1024 * 1024):
                    pass
    return True, f"Warmed {len(targets)} pinned path(s) from mount."
