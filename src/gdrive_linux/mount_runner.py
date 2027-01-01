"""Systemd ExecStart entry point that runs rclone mount from saved config."""

from __future__ import annotations

import os
import sys

from gdrive_linux.backend import build_mount_command, get_remote_info
from gdrive_linux.config import load_config


def main() -> int:
    """Validate configuration and exec rclone mount in the foreground."""
    cfg = load_config()
    info = get_remote_info(cfg.remote_name)
    if not info.exists or not info.has_token:
        print(
            f"gdrive-linux: remote '{cfg.remote_name}' is not configured/authorized.",
            file=sys.stderr,
        )
        return 1

    mount_point = cfg.expanded_mount_point()
    mount_point.mkdir(parents=True, exist_ok=True)

    sock_path = cfg.resolved_rc_socket()
    if sock_path is not None:
        sock_path.parent.mkdir(parents=True, exist_ok=True)
        sock_path.unlink(missing_ok=True)

    cmd = build_mount_command(cfg)
    os.execvp(cmd[0], cmd)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
