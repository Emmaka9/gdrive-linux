"""GTK4 / Libadwaita GUI application: Guided Setup Wizard and Control Panel."""

from __future__ import annotations

import sys
import threading
from pathlib import Path
from typing import Callable

import gi

gi.require_version("Gtk", "4.0")
gi.require_version("Adw", "1")
from gi.repository import Adw, Gio, GLib, Gtk  # noqa: E402

from gdrive_linux import APP_ID
from gdrive_linux.backend import (
    OAuthFlowHandle,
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
    normalize_rclone_duration,
    run_system_checks,
    set_autostart,
    sync_nautilus_bookmark,
    unmount_drive,
    validate_oauth_client,
    validate_remote_name,
    wait_oauth_flow,
)
from gdrive_linux.config import AppConfig, load_config, save_config

CACHE_SIZE_OPTIONS = ["5G", "10G", "25G", "50G", "100G"]
CACHE_AGE_OPTIONS = ["1h", "24h", "168h", "720h"]


def run_async(work: Callable[[], object], on_done: Callable[[object], None]) -> None:
    """Execute blocking work on a background thread and deliver result on the UI thread."""

    def _runner() -> None:
        result = work()
        GLib.idle_add(on_done, result)

    threading.Thread(target=_runner, daemon=True).start()


def make_combo_row(title: str, subtitle: str, options: list[str], selected: str) -> Adw.ComboRow:
    """Create an Adw.ComboRow backed by a Gtk.StringList."""
    row = Adw.ComboRow(title=title, subtitle=subtitle)
    model = Gtk.StringList.new(options)
    row.set_model(model)
    if selected in options:
        row.set_selected(options.index(selected))
    return row


def combo_value(row: Adw.ComboRow, options: list[str], fallback: str) -> str:
    idx = row.get_selected()
    return options[idx] if 0 <= idx < len(options) else fallback


class GDriveWindow(Adw.ApplicationWindow):
    """Main application window hosting the Setup Wizard and Control Panel."""

    def __init__(self, app: Adw.Application) -> None:
        super().__init__(application=app, title="Google Drive for Linux")
        self.set_default_size(680, 700)

        self.cfg: AppConfig = load_config()
        self.oauth_handle: OAuthFlowHandle | None = None
        self.oauth_authorized = False

        self.toast_overlay = Adw.ToastOverlay()
        self.set_content(self.toast_overlay)

        self.toolbar_view = Adw.ToolbarView()
        self.toast_overlay.set_child(self.toolbar_view)

        self.header = Adw.HeaderBar()
        self.header_title = Adw.WindowTitle(title="Google Drive for Linux", subtitle="")
        self.header.set_title_widget(self.header_title)
        self.toolbar_view.add_top_bar(self.header)

        self.main_stack = Gtk.Stack(transition_type=Gtk.StackTransitionType.CROSSFADE)
        self.toolbar_view.set_content(self.main_stack)

        self._build_wizard()
        self._build_dashboard()

        info = get_remote_info(self.cfg.remote_name)
        if self.cfg.setup_completed and info.exists and info.has_token:
            self.show_dashboard()
        else:
            self.show_wizard()

    def toast(self, message: str) -> None:
        self.toast_overlay.add_toast(Adw.Toast.new(message))

    # ------------------------------------------------------------------
    # Guided Setup Wizard
    # ------------------------------------------------------------------

    def _build_wizard(self) -> None:
        container = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=0)
        self.wizard_stack = Gtk.Stack(
            transition_type=Gtk.StackTransitionType.SLIDE_LEFT_RIGHT,
            vexpand=True,
        )
        container.append(self.wizard_stack)

        # Bottom navigation bar
        nav_bar = Gtk.Box(
            orientation=Gtk.Orientation.HORIZONTAL,
            spacing=12,
            margin_start=20,
            margin_end=20,
            margin_top=12,
            margin_bottom=16,
        )
        self.wiz_back_btn = Gtk.Button(label="Back")
        self.wiz_back_btn.connect("clicked", self._on_wizard_back)
        self.wiz_skip_btn = Gtk.Button(label="Dashboard")
        self.wiz_skip_btn.connect("clicked", lambda *_: self.show_dashboard())
        spacer = Gtk.Box(hexpand=True)
        self.wiz_step_label = Gtk.Label(css_classes=["dim-label"])
        self.wiz_next_btn = Gtk.Button(label="Next", css_classes=["suggested-action"])
        self.wiz_next_btn.connect("clicked", self._on_wizard_next)

        nav_bar.append(self.wiz_back_btn)
        nav_bar.append(self.wiz_skip_btn)
        nav_bar.append(spacer)
        nav_bar.append(self.wiz_step_label)
        nav_bar.append(self.wiz_next_btn)

        container.append(Gtk.Separator(orientation=Gtk.Orientation.HORIZONTAL))
        container.append(nav_bar)

        self.wizard_pages = ["checks", "oauth", "signin", "mount"]
        self._build_wizard_page_checks()
        self._build_wizard_page_oauth()
        self._build_wizard_page_signin()
        self._build_wizard_page_mount()

        self.main_stack.add_named(container, "wizard")

    def _wrap_prefs(self, *groups: Adw.PreferencesGroup) -> Gtk.ScrolledWindow:
        page = Adw.PreferencesPage()
        for grp in groups:
            page.add(grp)
        scroll = Gtk.ScrolledWindow(vexpand=True)
        scroll.set_child(page)
        return scroll

    def _build_wizard_page_checks(self) -> None:
        intro = Adw.PreferencesGroup(
            title="Welcome to Google Drive for Linux",
            description=(
                "Streams your Google Drive on demand at ~/GoogleDrive with a bounded local "
                "cache—just like Google Drive for Desktop on Windows—without filling up your SSD."
            ),
        )
        self.checks_group = Adw.PreferencesGroup(title="System Prerequisites")
        self.remotes_group = Adw.PreferencesGroup(
            title="Existing rclone Remotes",
            description="Existing remotes (such as health-upload's 'gdrive:') will be kept untouched.",
        )
        self.recheck_btn = Gtk.Button(label="Re-check", valign=Gtk.Align.CENTER)
        self.recheck_btn.connect("clicked", lambda *_: self._refresh_checks())
        self.checks_group.set_header_suffix(self.recheck_btn)

        self.check_rows: list[Adw.ActionRow] = []
        self.remote_rows: list[Adw.ActionRow] = []
        self.wizard_stack.add_named(
            self._wrap_prefs(intro, self.checks_group, self.remotes_group), "checks"
        )

    def _refresh_checks(self) -> None:
        for row in self.check_rows:
            self.checks_group.remove(row)
        self.check_rows.clear()
        for row in self.remote_rows:
            self.remotes_group.remove(row)
        self.remote_rows.clear()

        checks = run_system_checks()
        items = [
            ("rclone", checks.rclone_version or "Not installed", bool(checks.rclone_path)),
            ("FUSE 3 (fusermount)", checks.fusermount_path or "Missing", bool(checks.fusermount_path)),
            ("/dev/fuse access", "Read/Write OK" if checks.fuse_device_rw else "Unavailable", checks.fuse_device_rw),
            ("systemd --user", "Active" if checks.systemctl_user_ok else "Unavailable", checks.systemctl_user_ok),
            ("Ubuntu Files (Nautilus)", checks.nautilus_path or "Optional", True),
        ]
        for title, sub, ok in items:
            row = Adw.ActionRow(title=title, subtitle=sub)
            icon_name = "emblem-ok-symbolic" if ok else "dialog-error-symbolic"
            row.add_suffix(Gtk.Image.new_from_icon_name(icon_name))
            self.checks_group.add(row)
            self.check_rows.append(row)

        if checks.existing_remotes:
            for rem in checks.existing_remotes:
                rinfo = get_remote_info(rem)
                sub = f"type={rinfo.remote_type or '?'}  scope={rinfo.scope or 'default'}"
                row = Adw.ActionRow(title=f"{rem}:", subtitle=sub)
                self.remotes_group.add(row)
                self.remote_rows.append(row)
        else:
            row = Adw.ActionRow(title="No existing remotes found")
            self.remotes_group.add(row)
            self.remote_rows.append(row)

    def _build_wizard_page_oauth(self) -> None:
        mode_group = Adw.PreferencesGroup(
            title="OAuth Client Configuration",
            description=(
                "For best long-term speed and reliability, use your own free Google Cloud "
                "Desktop OAuth Client ID (takes ~3 minutes once)."
            ),
        )
        self.wiz_remote_entry = Adw.EntryRow(title="rclone Remote Name")
        self.wiz_remote_entry.set_text(self.cfg.remote_name)

        self.wiz_custom_oauth_switch = Adw.SwitchRow(
            title="Use Custom Google Cloud OAuth Client (Recommended)",
            subtitle="Disable only if you want rclone's shared OAuth client for quick testing",
        )
        self.wiz_custom_oauth_switch.set_active(self.cfg.auth_mode != "rclone_default")
        self.wiz_custom_oauth_switch.connect("notify::active", self._on_oauth_mode_toggled)

        self.wiz_client_id_entry = Adw.EntryRow(title="Google OAuth Client ID")
        self.wiz_client_secret_entry = Adw.PasswordEntryRow(title="Google OAuth Client Secret")

        mode_group.add(self.wiz_remote_entry)
        mode_group.add(self.wiz_custom_oauth_switch)
        mode_group.add(self.wiz_client_id_entry)
        mode_group.add(self.wiz_client_secret_entry)

        guide_group = Adw.PreferencesGroup(title="How to get a Google Cloud Desktop OAuth Client ID")
        open_console_btn = Gtk.Button(label="Open Google Cloud Console", valign=Gtk.Align.CENTER)
        open_console_btn.connect(
            "clicked",
            lambda *_: Gtk.UriLauncher.new("https://console.cloud.google.com/apis/credentials").launch(
                self, None, None
            ),
        )
        guide_group.set_header_suffix(open_console_btn)

        steps = [
            ("1. Create a Project", "In Google Cloud Console, create or select any personal project."),
            ("2. Enable Google Drive API", "Go to APIs & Services → Library → search 'Google Drive API' → Enable."),
            ("3. Configure OAuth Consent Screen", "Choose External → Testing → add your Gmail (e.g. emmaka993@gmail.com) under Test users."),
            ("4. Create OAuth Client ID", "APIs & Services → Credentials → Create Credentials → OAuth client ID → Desktop app."),
            ("5. Paste Client ID & Secret above", "Copy the generated Client ID and Client Secret into the fields above."),
        ]
        for title, sub in steps:
            guide_group.add(Adw.ActionRow(title=title, subtitle=sub))

        self.oauth_guide_group = guide_group
        self.wizard_stack.add_named(self._wrap_prefs(mode_group, guide_group), "oauth")

    def _on_oauth_mode_toggled(self, switch: Adw.SwitchRow, _param: object) -> None:
        active = switch.get_active()
        self.wiz_client_id_entry.set_sensitive(active)
        self.wiz_client_secret_entry.set_sensitive(active)
        self.oauth_guide_group.set_visible(active)

    def _build_wizard_page_signin(self) -> None:
        group = Adw.PreferencesGroup(
            title="Authorize Google Account",
            description=(
                "Click below to open Google sign-in in your browser and grant Drive access "
                "to your local rclone remote."
            ),
        )
        self.signin_status_row = Adw.ActionRow(
            title="Ready to sign in",
            subtitle="Your credentials are saved locally in ~/.config/rclone/rclone.conf",
        )
        self.signin_btn = Gtk.Button(
            label="Sign in with Google",
            valign=Gtk.Align.CENTER,
            css_classes=["suggested-action"],
        )
        self.signin_btn.connect("clicked", self._on_start_oauth)
        self.signin_cancel_btn = Gtk.Button(
            label="Cancel",
            valign=Gtk.Align.CENTER,
            visible=False,
            css_classes=["destructive-action"],
        )
        self.signin_cancel_btn.connect("clicked", self._on_cancel_oauth)
        self.signin_status_row.add_suffix(self.signin_btn)
        self.signin_status_row.add_suffix(self.signin_cancel_btn)

        self.signin_url_row = Adw.ActionRow(
            title="Browser Link Fallback",
            subtitle="If your browser doesn't open automatically, click Open Link.",
            visible=False,
        )
        self.signin_url_btn = Gtk.LinkButton(label="Open Auth Link", valign=Gtk.Align.CENTER)
        self.signin_url_row.add_suffix(self.signin_url_btn)

        group.add(self.signin_status_row)
        group.add(self.signin_url_row)
        self.wizard_stack.add_named(self._wrap_prefs(group), "signin")

    def _on_start_oauth(self, _btn: Gtk.Button) -> None:
        try:
            remote_name = validate_remote_name(self.wiz_remote_entry.get_text())
        except ValueError as err:
            self.toast(str(err))
            return

        custom = self.wiz_custom_oauth_switch.get_active()
        cid, csec = "", ""
        if custom:
            try:
                cid, csec = validate_oauth_client(
                    self.wiz_client_id_entry.get_text(),
                    self.wiz_client_secret_entry.get_text(),
                )
            except ValueError as err:
                self.toast(str(err))
                return

        self.signin_btn.set_sensitive(False)
        self.signin_cancel_btn.set_visible(True)
        self.signin_status_row.set_title("Waiting for Google sign-in in browser...")
        self.signin_status_row.set_subtitle("Complete authorization in Chrome/Firefox to continue.")
        self.wiz_next_btn.set_sensitive(False)

        self.oauth_handle = launch_oauth_flow(remote_name, client_id=cid, client_secret=csec)

        def _wait() -> tuple[bool, str]:
            assert self.oauth_handle is not None
            return wait_oauth_flow(
                self.oauth_handle,
                on_url=lambda url: GLib.idle_add(self._show_auth_url, url),
            )

        def _done(result: object) -> None:
            ok, msg = result  # type: ignore[misc]
            self.oauth_handle = None
            self.signin_btn.set_sensitive(True)
            self.signin_cancel_btn.set_visible(False)
            self.signin_url_row.set_visible(False)
            if ok:
                self.oauth_authorized = True
                self.cfg.remote_name = remote_name
                self.cfg.auth_mode = "custom_oauth" if custom else "rclone_default"
                self.signin_status_row.set_title("Google account authorized")
                self.signin_status_row.set_subtitle(f"Remote '{remote_name}:' is ready. Click Next.")
                self.wiz_next_btn.set_sensitive(True)
                self.toast("Google Drive authorized!")
            else:
                self.signin_status_row.set_title("Authorization did not complete")
                self.signin_status_row.set_subtitle(msg.splitlines()[-1] if msg else "Failed")
                self.wiz_next_btn.set_sensitive(self.oauth_authorized)

        run_async(_wait, _done)

    def _show_auth_url(self, url: str) -> None:
        self.signin_url_btn.set_uri(url)
        self.signin_url_row.set_visible(True)

    def _on_cancel_oauth(self, _btn: Gtk.Button) -> None:
        if self.oauth_handle is not None:
            self.oauth_handle.cancel()

    def _build_wizard_page_mount(self) -> None:
        group = Adw.PreferencesGroup(
            title="Mount Folder, Cache & Startup",
            description="Choose where Google Drive appears and how much local disk cache it may use.",
        )
        self.wiz_mount_entry = Adw.EntryRow(title="Mount Folder")
        self.wiz_mount_entry.set_text(self.cfg.mount_point)
        browse_btn = Gtk.Button(label="Browse", valign=Gtk.Align.CENTER)
        browse_btn.connect("clicked", lambda *_: self._pick_folder(self.wiz_mount_entry))
        self.wiz_mount_entry.add_suffix(browse_btn)

        self.wiz_cache_size = make_combo_row(
            "Max Local Cache Size",
            "Cached chunks are evicted automatically above this cap",
            CACHE_SIZE_OPTIONS,
            self.cfg.vfs_cache_max_size,
        )
        self.wiz_cache_age = make_combo_row(
            "Max Local Cache Retention",
            "How long unused cached files remain locally (168h = 7 days, 720h = 30 days)",
            CACHE_AGE_OPTIONS,
            normalize_rclone_duration(self.cfg.vfs_cache_max_age),
        )
        self.wiz_autostart = Adw.SwitchRow(
            title="Auto-mount on login",
            subtitle="Runs via systemd --user service",
        )
        self.wiz_autostart.set_active(self.cfg.autostart)

        self.wiz_bookmark = Adw.SwitchRow(
            title="Add to Ubuntu Files sidebar",
            subtitle="Pins a 'Google Drive' bookmark in Nautilus",
        )
        self.wiz_bookmark.set_active(self.cfg.nautilus_bookmark)

        group.add(self.wiz_mount_entry)
        group.add(self.wiz_cache_size)
        group.add(self.wiz_cache_age)
        group.add(self.wiz_autostart)
        group.add(self.wiz_bookmark)
        self.wizard_stack.add_named(self._wrap_prefs(group), "mount")

    def _pick_folder(self, entry: Adw.EntryRow) -> None:
        dialog = Gtk.FileDialog(title="Select Google Drive Mount Folder")

        def _on_select(dlg: Gtk.FileDialog, res: Gio.AsyncResult) -> None:
            try:
                folder = dlg.select_folder_finish(res)
                if folder and folder.get_path():
                    entry.set_text(folder.get_path())
            except GLib.Error:
                pass

        dialog.select_folder(self, None, _on_select)

    def show_wizard(self) -> None:
        self._refresh_checks()
        self.oauth_authorized = False
        info = get_remote_info(self.cfg.remote_name)
        if info.exists and info.has_token and info.scope == "drive":
            self.oauth_authorized = True
        self.main_stack.set_visible_child_name("wizard")
        self._set_wizard_page(0)

    def _set_wizard_page(self, idx: int) -> None:
        page = self.wizard_pages[idx]
        self.wizard_stack.set_visible_child_name(page)
        self.wiz_back_btn.set_sensitive(idx > 0)
        self.wiz_skip_btn.set_visible(self.cfg.setup_completed)
        self.wiz_step_label.set_text(f"Step {idx + 1} of {len(self.wizard_pages)}")
        self.header_title.set_subtitle("Guided Setup Wizard")

        if page == "signin":
            info = get_remote_info(self.wiz_remote_entry.get_text().strip() or self.cfg.remote_name)
            if self.oauth_authorized or (info.exists and info.has_token and info.scope == "drive"):
                self.oauth_authorized = True
                self.signin_status_row.set_title(f"Remote '{info.name}:' is already authorized")
                self.signin_status_row.set_subtitle("Click Next to continue, or Sign in again to re-authorize.")
            self.wiz_next_btn.set_sensitive(self.oauth_authorized)
        else:
            self.wiz_next_btn.set_sensitive(True)

        self.wiz_next_btn.set_label(
            "Finish & Mount" if idx == len(self.wizard_pages) - 1 else "Next"
        )

    def _on_wizard_back(self, _btn: Gtk.Button) -> None:
        cur = self.wizard_pages.index(self.wizard_stack.get_visible_child_name())
        if cur > 0:
            self._set_wizard_page(cur - 1)

    def _on_wizard_next(self, _btn: Gtk.Button) -> None:
        cur = self.wizard_pages.index(self.wizard_stack.get_visible_child_name())
        page = self.wizard_pages[cur]
        if page == "oauth":
            try:
                rname = validate_remote_name(self.wiz_remote_entry.get_text())
            except ValueError as err:
                self.toast(str(err))
                return
            rinfo = get_remote_info(rname)
            if rinfo.exists and rinfo.scope == "drive.file":
                self.toast(f"'{rname}:' is a restricted drive.file remote; pick another name like 'gdrive-linux'.")
                return
            if self.wiz_custom_oauth_switch.get_active() and not (rinfo.exists and rinfo.has_token):
                try:
                    validate_oauth_client(
                        self.wiz_client_id_entry.get_text(),
                        self.wiz_client_secret_entry.get_text(),
                    )
                except ValueError as err:
                    self.toast(str(err))
                    return

        if cur < len(self.wizard_pages) - 1:
            self._set_wizard_page(cur + 1)
            return

        # Finalize setup
        self.cfg.remote_name = validate_remote_name(self.wiz_remote_entry.get_text())
        self.cfg.mount_point = self.wiz_mount_entry.get_text().strip() or "~/GoogleDrive"
        self.cfg.vfs_cache_max_size = combo_value(self.wiz_cache_size, CACHE_SIZE_OPTIONS, "10G")
        self.cfg.vfs_cache_max_age = combo_value(self.wiz_cache_age, CACHE_AGE_OPTIONS, "24h")
        self.cfg.autostart = self.wiz_autostart.get_active()
        self.cfg.nautilus_bookmark = self.wiz_bookmark.get_active()
        self.cfg.setup_completed = True
        save_config(self.cfg)

        self.wiz_next_btn.set_sensitive(False)

        def _finish() -> tuple[bool, str]:
            sync_nautilus_bookmark(self.cfg, self.cfg.nautilus_bookmark)
            set_autostart(self.cfg, self.cfg.autostart)
            return mount_drive(self.cfg)

        def _done(res: object) -> None:
            ok, msg = res  # type: ignore[misc]
            self.wiz_next_btn.set_sensitive(True)
            self.toast(msg)
            if ok:
                self.show_dashboard()

        run_async(_finish, _done)

    # ------------------------------------------------------------------
    # Control Panel / Dashboard
    # ------------------------------------------------------------------

    def _build_dashboard(self) -> None:
        mount_group = Adw.PreferencesGroup(title="Google Drive Mount")
        self.dash_status_row = Adw.ActionRow(title="Checking status...")
        self.dash_mount_btn = Gtk.Button(label="Mount", valign=Gtk.Align.CENTER)
        self.dash_mount_btn.connect("clicked", self._on_toggle_mount)
        self.dash_open_btn = Gtk.Button(label="Open Folder", valign=Gtk.Align.CENTER)
        self.dash_open_btn.connect("clicked", self._on_open_folder)
        self.dash_status_row.add_suffix(self.dash_open_btn)
        self.dash_status_row.add_suffix(self.dash_mount_btn)

        web_row = Adw.ActionRow(
            title="Google Drive on the Web",
            subtitle="Edit native Google Docs, Sheets, and Slides in Chrome",
        )
        open_web_btn = Gtk.Button(label="Open Web", valign=Gtk.Align.CENTER)
        open_web_btn.connect(
            "clicked",
            lambda *_: Gtk.UriLauncher.new("https://drive.google.com").launch(self, None, None),
        )
        shortcut_btn = Gtk.Button(label="Add App Icon", valign=Gtk.Align.CENTER)
        shortcut_btn.connect("clicked", self._on_install_shortcut)
        web_row.add_suffix(shortcut_btn)
        web_row.add_suffix(open_web_btn)

        mount_group.add(self.dash_status_row)
        mount_group.add(web_row)

        storage_group = Adw.PreferencesGroup(title="Storage & Local VFS Cache")
        self.dash_cache_row = Adw.ActionRow(title="Local Cache Usage", subtitle="Calculating...")
        clear_cache_btn = Gtk.Button(label="Clear Cache", valign=Gtk.Align.CENTER)
        clear_cache_btn.connect("clicked", self._on_clear_cache)
        self.dash_cache_row.add_suffix(clear_cache_btn)

        self.dash_quota_row = Adw.ActionRow(
            title="Cloud Storage Quota",
            subtitle="Click Check to query Google Drive",
        )
        quota_btn = Gtk.Button(label="Check", valign=Gtk.Align.CENTER)
        quota_btn.connect("clicked", self._on_check_quota)
        self.dash_quota_row.add_suffix(quota_btn)

        storage_group.add(self.dash_cache_row)
        storage_group.add(self.dash_quota_row)

        prefs_group = Adw.PreferencesGroup(title="Preferences & Diagnostics")
        self.dash_autostart = Adw.SwitchRow(
            title="Auto-mount on login",
            subtitle="Managed by systemd --user",
        )
        self.dash_autostart.connect("notify::active", self._on_dash_autostart)

        self.dash_bookmark = Adw.SwitchRow(
            title="Pin in Ubuntu Files sidebar",
            subtitle="Adds Google Drive bookmark in Nautilus",
        )
        self.dash_bookmark.connect("notify::active", self._on_dash_bookmark)

        self.dash_cache_size = make_combo_row(
            "Max Local Cache Size",
            "Takes effect on next mount/remount",
            CACHE_SIZE_OPTIONS,
            self.cfg.vfs_cache_max_size,
        )
        self.dash_cache_size.connect("notify::selected", self._on_dash_cache_pref)

        logs_row = Adw.ActionRow(
            title="Service Logs & Diagnostics",
            subtitle="View recent systemd journal output",
        )
        logs_btn = Gtk.Button(label="View Logs", valign=Gtk.Align.CENTER)
        logs_btn.connect("clicked", self._on_show_logs)
        wizard_btn = Gtk.Button(label="Setup Wizard", valign=Gtk.Align.CENTER)
        wizard_btn.connect("clicked", lambda *_: self.show_wizard())
        logs_row.add_suffix(logs_btn)
        logs_row.add_suffix(wizard_btn)

        prefs_group.add(self.dash_autostart)
        prefs_group.add(self.dash_bookmark)
        prefs_group.add(self.dash_cache_size)
        prefs_group.add(logs_row)

        self.main_stack.add_named(
            self._wrap_prefs(mount_group, storage_group, prefs_group), "dashboard"
        )

    def show_dashboard(self) -> None:
        self.cfg = load_config()
        self.header_title.set_subtitle(f"Remote: {self.cfg.remote_name}:")
        self.main_stack.set_visible_child_name("dashboard")
        self.refresh_dashboard()

    def refresh_dashboard(self) -> None:
        st = get_mount_status(self.cfg)
        cache = get_cache_stats(self.cfg)

        if st.mounted:
            self.dash_status_row.set_title(f"Mounted at {st.mount_point}")
            self.dash_status_row.set_subtitle(f"Service: {st.service_active} • Remote: {self.cfg.remote_name}:")
            self.dash_mount_btn.set_label("Unmount")
            self.dash_mount_btn.remove_css_class("suggested-action")
            self.dash_open_btn.set_sensitive(True)
        else:
            self.dash_status_row.set_title(f"Unmounted ({st.mount_point})")
            self.dash_status_row.set_subtitle(f"Service: {st.service_active}")
            self.dash_mount_btn.set_label("Mount")
            self.dash_mount_btn.add_css_class("suggested-action")
            self.dash_open_btn.set_sensitive(False)

        self.dash_cache_row.set_subtitle(
            f"{format_bytes(cache.bytes_used)} used / {self.cfg.vfs_cache_max_size} cap ({cache.file_count} cached files)"
        )

        # Sync switches without triggering redundant saves
        self.dash_autostart.handler_block_by_func(self._on_dash_autostart)
        self.dash_autostart.set_active(st.autostart_enabled)
        self.dash_autostart.handler_unblock_by_func(self._on_dash_autostart)

        self.dash_bookmark.handler_block_by_func(self._on_dash_bookmark)
        self.dash_bookmark.set_active(self.cfg.nautilus_bookmark)
        self.dash_bookmark.handler_unblock_by_func(self._on_dash_bookmark)

    def _on_toggle_mount(self, _btn: Gtk.Button) -> None:
        self.dash_mount_btn.set_sensitive(False)
        currently_mounted = get_mount_status(self.cfg).mounted

        def _work() -> tuple[bool, str]:
            return unmount_drive(self.cfg) if currently_mounted else mount_drive(self.cfg)

        def _done(res: object) -> None:
            _ok, msg = res  # type: ignore[misc]
            self.dash_mount_btn.set_sensitive(True)
            self.toast(msg)
            GLib.timeout_add(600, lambda: (self.refresh_dashboard(), False)[1])

        run_async(_work, _done)

    def _on_open_folder(self, _btn: Gtk.Button) -> None:
        uri = Path(self.cfg.expanded_mount_point()).as_uri()
        Gtk.UriLauncher.new(uri).launch(self, None, None)

    def _on_install_shortcut(self, _btn: Gtk.Button) -> None:
        path = install_web_app_shortcut()
        self.toast(f"Added app shortcut: {path.name}")

    def _on_clear_cache(self, _btn: Gtk.Button) -> None:
        def _work() -> tuple[bool, str]:
            return clear_cache(self.cfg, remount=True)

        def _done(res: object) -> None:
            _ok, msg = res  # type: ignore[misc]
            self.toast(msg)
            self.refresh_dashboard()

        run_async(_work, _done)

    def _on_check_quota(self, btn: Gtk.Button) -> None:
        btn.set_sensitive(False)
        self.dash_quota_row.set_subtitle("Querying Google Drive...")

        def _done(res: object) -> None:
            ok, msg = res  # type: ignore[misc]
            btn.set_sensitive(True)
            self.dash_quota_row.set_subtitle(msg)
            if not ok:
                self.toast("Failed to query quota.")

        run_async(lambda: get_drive_quota(self.cfg), _done)

    def _on_dash_autostart(self, switch: Adw.SwitchRow, _param: object) -> None:
        enabled = switch.get_active()
        self.cfg.autostart = enabled
        save_config(self.cfg)
        ok, msg = set_autostart(self.cfg, enabled)
        self.toast(msg if ok else f"Autostart error: {msg}")

    def _on_dash_bookmark(self, switch: Adw.SwitchRow, _param: object) -> None:
        enabled = switch.get_active()
        self.cfg.nautilus_bookmark = enabled
        save_config(self.cfg)
        sync_nautilus_bookmark(self.cfg, enabled)
        self.toast("Ubuntu Files bookmark updated.")

    def _on_dash_cache_pref(self, row: Adw.ComboRow, _param: object) -> None:
        self.cfg.vfs_cache_max_size = combo_value(row, CACHE_SIZE_OPTIONS, "10G")
        save_config(self.cfg)
        self.refresh_dashboard()
        self.toast("Cache cap saved (remount to apply).")

    def _on_show_logs(self, _btn: Gtk.Button) -> None:
        win = Adw.Window(title="gdrive-linux Service Logs", transient_for=self)
        win.set_default_size(700, 440)
        tv = Adw.ToolbarView()
        hb = Adw.HeaderBar()
        refresh_btn = Gtk.Button(label="Refresh")
        hb.pack_end(refresh_btn)
        tv.add_top_bar(hb)

        text_view = Gtk.TextView(editable=False, monospace=True, wrap_mode=Gtk.WrapMode.WORD_CHAR)
        text_view.set_margin_start(12)
        text_view.set_margin_end(12)
        text_view.set_margin_top(12)
        text_view.set_margin_bottom(12)
        scroll = Gtk.ScrolledWindow()
        scroll.set_child(text_view)
        tv.set_content(scroll)
        win.set_content(tv)

        def _load() -> None:
            text_view.get_buffer().set_text(get_service_logs())

        refresh_btn.connect("clicked", lambda *_: _load())
        _load()
        win.present()


class GDriveApp(Adw.Application):
    """Libadwaita Application wrapper."""

    def __init__(self) -> None:
        super().__init__(application_id=APP_ID, flags=Gio.ApplicationFlags.FLAGS_NONE)

    def do_activate(self) -> None:
        win = self.props.active_window
        if not win:
            win = GDriveWindow(self)
        win.present()


def main() -> int:
    app = GDriveApp()
    return app.run(sys.argv)


if __name__ == "__main__":
    raise SystemExit(main())
