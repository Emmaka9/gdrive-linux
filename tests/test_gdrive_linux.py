"""Unit tests for gdrive-linux."""

from __future__ import annotations

import os
import sys
import tempfile
import unittest
from pathlib import Path
from unittest import mock

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "src"))

from gdrive_linux.backend import (  # noqa: E402
    build_mount_command,
    clear_cache,
    format_bytes,
    get_cache_stats,
    get_remote_info,
    install_web_app_shortcut,
    normalize_rclone_duration,
    render_systemd_unit,
    sync_nautilus_bookmark,
    validate_oauth_client,
    validate_remote_name,
)
from gdrive_linux.config import AppConfig, load_config, save_config  # noqa: E402


class TestGDriveLinux(unittest.TestCase):
    def setUp(self) -> None:
        self.tmp = tempfile.TemporaryDirectory()
        self.root = Path(self.tmp.name)
        self.env_patch = mock.patch.dict(
            os.environ,
            {
                "XDG_CONFIG_HOME": str(self.root / "config"),
                "XDG_CACHE_HOME": str(self.root / "cache"),
                "XDG_DATA_HOME": str(self.root / "data"),
                "RCLONE_CONFIG": str(self.root / "config" / "rclone" / "rclone.conf"),
            },
        )
        self.env_patch.start()

    def tearDown(self) -> None:
        self.env_patch.stop()
        self.tmp.cleanup()

    def test_config_roundtrip(self) -> None:
        cfg = AppConfig(remote_name="emmaka993", mount_point=str(self.root / "Drive"), vfs_cache_max_size="25G")
        save_config(cfg)
        loaded = load_config()
        self.assertEqual(loaded.remote_name, "emmaka993")
        self.assertEqual(loaded.vfs_cache_max_size, "25G")

    def test_validate_remote_name(self) -> None:
        self.assertEqual(validate_remote_name("gdrive-linux:"), "gdrive-linux")
        with self.assertRaises(ValueError):
            validate_remote_name("bad remote!")

    def test_validate_oauth_client(self) -> None:
        cid, sec = validate_oauth_client(" 123-abc.apps.googleusercontent.com ", " sec123 ")
        self.assertEqual(cid, "123-abc.apps.googleusercontent.com")
        self.assertEqual(sec, "sec123")
        with self.assertRaises(ValueError):
            validate_oauth_client("1234567890", "sec")

    def test_remote_info_reads_conf_safely(self) -> None:
        rconf = self.root / "config" / "rclone" / "rclone.conf"
        rconf.parent.mkdir(parents=True, exist_ok=True)
        rconf.write_text(
            "[gdrive]\n"
            "type = drive\n"
            "scope = drive.file\n"
            "token = {\"access_token\":\"x\"}\n\n"
            "[gdrive-linux]\n"
            "type = drive\n"
            "scope = drive\n"
            "client_id = 123.apps.googleusercontent.com\n"
            "token = {\"access_token\":\"y\"}\n",
            encoding="utf-8",
        )
        old = get_remote_info("gdrive")
        self.assertTrue(old.exists)
        self.assertEqual(old.scope, "drive.file")
        new = get_remote_info("gdrive-linux")
        self.assertTrue(new.exists)
        self.assertTrue(new.has_client_id)
        self.assertTrue(new.has_token)
        self.assertEqual(new.scope, "drive")

    def test_mount_command_and_systemd_unit(self) -> None:
        self.assertEqual(normalize_rclone_duration("7d"), "168h")
        self.assertEqual(normalize_rclone_duration("30d"), "720h")
        self.assertEqual(normalize_rclone_duration("24h"), "24h")
        cfg = AppConfig(
            remote_name="gdrive-linux",
            mount_point=str(self.root / "GoogleDrive"),
            vfs_cache_max_age="7d",
        )
        cmd = build_mount_command(cfg)
        self.assertEqual(cmd[:3], ["rclone", "mount", "gdrive-linux:"])
        self.assertIn("--vfs-cache-mode", cmd)
        self.assertIn("full", cmd)
        self.assertIn("168h", cmd)
        unit = render_systemd_unit(cfg)
        self.assertIn("Description=Google Drive Virtual Filesystem", unit)
        self.assertIn("ExecStart=", unit)

    def test_nautilus_bookmark_preserves_other_entries(self) -> None:
        cfg = AppConfig(mount_point=str(self.root / "GoogleDrive"))
        bfile = self.root / "config" / "gtk-3.0" / "bookmarks"
        bfile.parent.mkdir(parents=True, exist_ok=True)
        bfile.write_text("file:///tmp/projects Projects\n", encoding="utf-8")

        sync_nautilus_bookmark(cfg, True)
        content = bfile.read_text(encoding="utf-8")
        self.assertIn("file:///tmp/projects Projects", content)
        self.assertIn("Google Drive", content)

        sync_nautilus_bookmark(cfg, False)
        content2 = bfile.read_text(encoding="utf-8")
        self.assertIn("file:///tmp/projects Projects", content2)
        self.assertNotIn("Google Drive", content2)

    def test_cache_stats_and_clear(self) -> None:
        cfg = AppConfig(remote_name="gdrive-linux", mount_point=str(self.root / "GoogleDrive"))
        vfs_dir = self.root / "cache" / "rclone" / "vfs" / "gdrive-linux"
        vfs_dir.mkdir(parents=True, exist_ok=True)
        (vfs_dir / "sample.bin").write_bytes(b"a" * 2048)

        stats = get_cache_stats(cfg)
        self.assertEqual(stats.bytes_used, 2048)
        self.assertEqual(stats.file_count, 1)
        self.assertEqual(format_bytes(2048), "2.0 KiB")

        with mock.patch("gdrive_linux.backend.get_mount_status") as m_st:
            m_st.return_value = mock.Mock(mounted=False)
            ok, _msg = clear_cache(cfg)
            self.assertTrue(ok)
        self.assertEqual(get_cache_stats(cfg).bytes_used, 0)

    def test_web_shortcut(self) -> None:
        path = install_web_app_shortcut()
        self.assertTrue(path.is_file())
        self.assertIn("https://drive.google.com", path.read_text(encoding="utf-8"))


    def test_rc_and_cache_options_in_mount_and_unit(self) -> None:
        sock = Path("/tmp/gdrive-test-rc.sock")
        cfg = AppConfig(
            remote_name="gdrive",
            mount_point="/tmp/gdrive-test-drive",
            vfs_cache_max_size="40G",
            vfs_cache_min_free_space="20G",
            vfs_cache_max_age="720h",
            vfs_refresh=True,
            rc_enabled=True,
            rc_socket_path=str(sock),
        )
        cmd = build_mount_command(cfg)
        self.assertIn("--vfs-cache-min-free-space", cmd)
        self.assertIn("20G", cmd)
        self.assertIn("--vfs-refresh", cmd)
        self.assertIn("--rc", cmd)
        self.assertIn(f"unix://{sock}", cmd)
        unit = render_systemd_unit(cfg)
        self.assertIn(f'ExecStartPre=-/bin/rm -f "{sock}"', unit)

    def test_pin_paths_empty(self) -> None:
        from gdrive_linux.backend import pin_paths

        cfg = AppConfig(pinned_paths=[])
        ok, msg = pin_paths(cfg)
        self.assertTrue(ok)
        self.assertIn("No pinned paths", msg)


if __name__ == "__main__":
    unittest.main()
