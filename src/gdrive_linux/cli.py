"""Command-line interface for gdrive-linux."""

from __future__ import annotations

import argparse
import getpass
import sys

from gdrive_linux.backend import (
    check_health,
    clear_cache,
    format_bytes,
    get_cache_stats,
    get_drive_quota,
    get_mount_status,
    get_remote_info,
    get_service_logs,
    install_web_app_shortcut,
    launch_oauth_flow,
    mount_drive,
    pin_paths,
    run_system_checks,
    set_autostart,
    sync_nautilus_bookmark,
    unmount_drive,
    validate_oauth_client,
    validate_remote_name,
    wait_oauth_flow,
)
from gdrive_linux.config import load_config, save_config


def cmd_doctor() -> int:
    checks = run_system_checks()
    print(f"rclone:         {checks.rclone_version or 'MISSING'}")
    print(f"fusermount:     {checks.fusermount_path or 'MISSING'}")
    print(f"/dev/fuse r/w:  {'OK' if checks.fuse_device_rw else 'NO'}")
    print(f"systemd --user: {'OK' if checks.systemctl_user_ok else 'NO'}")
    print(f"nautilus:       {checks.nautilus_path or 'not found'}")
    print(f"remotes:        {', '.join(checks.existing_remotes) or '(none)'}")
    return 0 if checks.ready else 1


def cmd_status() -> int:
    cfg = load_config()
    st = get_mount_status(cfg)
    info = get_remote_info(cfg.remote_name)
    cache = get_cache_stats(cfg)
    print(f"Remote:         {cfg.remote_name}: ({'authorized' if info.has_token else 'not authorized'})")
    print(f"Mount point:    {st.mount_point}")
    print(f"Mounted:        {'YES' if st.mounted else 'NO'}")
    print(f"Systemd unit:   {st.service_active} (autostart: {'enabled' if st.autostart_enabled else 'disabled'})")
    print(f"Local cache:    {format_bytes(cache.bytes_used)} / {cfg.vfs_cache_max_size} ({cache.file_count} files)")
    return 0


def cmd_setup(args: argparse.Namespace) -> int:
    cfg = load_config()
    print("=== Google Drive for Linux — Guided Setup ===")
    existing = run_system_checks().existing_remotes
    if existing:
        print(f"Existing rclone remotes (will NOT be touched): {', '.join(existing)}")

    default_remote = args.remote or cfg.remote_name
    remote_input = input(f"Remote name [{default_remote}]: ").strip() or default_remote
    try:
        remote_name = validate_remote_name(remote_input)
    except ValueError as err:
        print(f"Error: {err}", file=sys.stderr)
        return 1

    if remote_name in existing:
        info = get_remote_info(remote_name)
        if info.scope == "drive.file":
            confirm = input(
                f"Warning: '{remote_name}' already exists with restricted scope 'drive.file'. Overwrite/update it? [y/N]: "
            ).strip().lower()
            if confirm != "y":
                print("Cancelled. Choose a different remote name such as 'gdrive-linux'.")
                return 1

    print("\nFor long-term daily reliability, use your own free Google Cloud Desktop OAuth Client ID.")
    print("Leave Client ID blank to use rclone's shared OAuth client.")
    client_id = (args.client_id or input("Google OAuth Client ID (optional): ")).strip()
    client_secret = ""
    if client_id:
        raw_secret = args.client_secret or getpass.getpass("Google OAuth Client Secret: ")
        try:
            client_id, client_secret = validate_oauth_client(client_id, raw_secret)
        except ValueError as err:
            print(f"Error: {err}", file=sys.stderr)
            return 1

    mount_input = (args.mount_point or input(f"Mount folder [{cfg.mount_point}]: ")).strip() or cfg.mount_point
    cache_size = (args.cache_size or input(f"Max local VFS cache size [{cfg.vfs_cache_max_size}]: ")).strip() or cfg.vfs_cache_max_size

    print("\nStarting browser sign-in...")
    handle = launch_oauth_flow(remote_name, client_id=client_id, client_secret=client_secret)
    ok, msg = wait_oauth_flow(
        handle,
        on_url=lambda url: print(f"\nAuth URL (if browser did not open):\n  {url}\n"),
        on_log=lambda line: print(f"  {line}"),
    )
    if not ok:
        print(f"Authorization failed: {msg}", file=sys.stderr)
        return 1

    cfg.remote_name = remote_name
    cfg.mount_point = mount_input
    cfg.vfs_cache_max_size = cache_size
    cfg.auth_mode = "custom_oauth" if client_id else "rclone_default"
    cfg.setup_completed = True
    save_config(cfg)

    sync_nautilus_bookmark(cfg, cfg.nautilus_bookmark)
    set_autostart(cfg, cfg.autostart)
    ok, m_msg = mount_drive(cfg)
    print(m_msg)
    return 0 if ok else 1


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        prog="gdrive-linux",
        description="Google Drive virtual filesystem and control tool for Ubuntu/Linux",
    )
    sub = parser.add_subparsers(dest="command")

    sub.add_parser("gui", help="Launch the GTK4/Libadwaita control panel & wizard (default)")
    sub.add_parser("doctor", help="Check system dependencies and existing remotes")
    sub.add_parser("status", help="Show mount, service, and VFS cache status")
    sub.add_parser("mount", help="Mount Google Drive via systemd user service")
    sub.add_parser("unmount", help="Unmount Google Drive")
    sub.add_parser("quota", help="Show Google Drive cloud storage quota")
    sub.add_parser("health", help="Verify remote auth, mount, and RC responsiveness")
    pin_p = sub.add_parser("pin", help="Warm/refresh pinned paths in the VFS cache")
    pin_p.add_argument("paths", nargs="*", help="Relative paths to pin (defaults to config pinned_paths)")
    sub.add_parser("logs", help="Show systemd service logs")
    sub.add_parser("web-shortcut", help="Install Google Drive Chrome/Web App shortcut")

    cache_p = sub.add_parser("cache-clear", help="Clear local VFS cache")
    cache_p.add_argument("--remount", action="store_true", help="Remount after clearing cache")

    setup_p = sub.add_parser("setup", help="Run the guided CLI setup wizard")
    setup_p.add_argument("--remote", help="rclone remote name")
    setup_p.add_argument("--client-id", help="Google Cloud OAuth Client ID")
    setup_p.add_argument("--client-secret", help="Google Cloud OAuth Client Secret")
    setup_p.add_argument("--mount-point", help="Local mount folder")
    setup_p.add_argument("--cache-size", help="Max VFS cache size (e.g. 10G)")
    return parser


def main(argv: list[str] | None = None) -> int:
    parser = build_parser()
    args = parser.parse_args(argv)
    cmd = args.command or "gui"

    if cmd == "gui":
        from gdrive_linux.app import main as gui_main

        return gui_main()
    if cmd == "doctor":
        return cmd_doctor()
    if cmd == "status":
        return cmd_status()
    if cmd == "setup":
        return cmd_setup(args)
    cfg = load_config()
    if cmd == "mount":
        ok, msg = mount_drive(cfg)
        print(msg)
        return 0 if ok else 1
    if cmd == "unmount":
        ok, msg = unmount_drive(cfg)
        print(msg)
        return 0 if ok else 1
    if cmd == "quota":
        ok, msg = get_drive_quota(cfg)
        print(msg)
        return 0 if ok else 1
    if cmd == "health":
        ok, msg = check_health(cfg)
        print(msg)
        return 0 if ok else 1
    if cmd == "pin":
        ok, msg = pin_paths(cfg, args.paths or None)
        print(msg)
        return 0 if ok else 1
    if cmd == "logs":
        print(get_service_logs())
        return 0
    if cmd == "cache-clear":
        ok, msg = clear_cache(cfg, remount=args.remount)
        print(msg)
        return 0 if ok else 1
    if cmd == "web-shortcut":
        path = install_web_app_shortcut()
        print(f"Installed shortcut: {path}")
        return 0
    parser.print_help()
    return 1


if __name__ == "__main__":
    raise SystemExit(main())
