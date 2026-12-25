#!/usr/bin/python3
"""GNOME / Linux AppIndicator system tray launcher for Agent Session Manager."""

from __future__ import annotations

import os
from pathlib import Path
import shutil
import signal
import socket
import subprocess
import sys
import threading
import time
import webbrowser

APP_ID = "agent-session-manager"
BASE_DIR = Path(__file__).resolve().parent
DEFAULT_HOST = "127.0.0.1"
DEFAULT_PORT = 8765


def get_server_config() -> tuple[str, int]:
    """Return the bind host and validated TCP port from environment variables."""
    host = os.environ.get("HOST", DEFAULT_HOST).strip() or DEFAULT_HOST
    raw_port = os.environ.get("PORT", str(DEFAULT_PORT)).strip()
    try:
        port = int(raw_port)
        if not (1 <= port <= 65535):
            port = DEFAULT_PORT
    except ValueError:
        port = DEFAULT_PORT
    return host, port


def build_dashboard_url(host: str, port: int) -> str:
    """Return the local HTTP URL for the Agent Session Manager dashboard."""
    connect_host = DEFAULT_HOST if host in ("0.0.0.0", "::", "") else host
    return f"http://{connect_host}:{port}"


def is_port_open(host: str, port: int, timeout: float = 0.3) -> bool:
    """Return True when a TCP service is accepting connections on (host, port)."""
    connect_host = DEFAULT_HOST if host in ("0.0.0.0", "::", "") else host
    try:
        with socket.create_connection((connect_host, port), timeout=timeout):
            return True
    except OSError:
        return False


def build_uvicorn_cmd(base_dir: Path, host: str, port: int) -> list[str]:
    """Build the uvicorn command, or run.sh when the packages are not installed yet."""
    python_bin = base_dir / "venv" / "bin" / "python"
    if not python_bin.exists():
        return [str(base_dir / "run.sh")]
    return [
        str(python_bin),
        "-m",
        "uvicorn",
        "core.app:app",
        "--host",
        host,
        "--port",
        str(port),
        "--app-dir",
        str(base_dir),
        "--log-level",
        "info",
    ]


def open_url(url: str) -> None:
    """Open the dashboard URL in the user's default browser."""
    xdg_open = shutil.which("xdg-open")
    if xdg_open:
        try:
            subprocess.Popen(
                [xdg_open, url],
                start_new_session=True,
                stdout=subprocess.DEVNULL,
                stderr=subprocess.DEVNULL,
            )
            return
        except OSError:
            pass
    webbrowser.open(url)


def _load_gtk_indicator():
    """Import Gtk, GLib, and AyatanaAppIndicator3 (or AppIndicator3 fallback)."""
    import gi

    gi.require_version("Gtk", "3.0")
    from gi.repository import GLib, Gtk

    indicator_mod = None
    for namespace in ("AyatanaAppIndicator3", "AppIndicator3"):
        try:
            gi.require_version(namespace, "0.1")
            indicator_mod = __import__(f"gi.repository.{namespace}", fromlist=[namespace])
            break
        except (ImportError, ValueError):
            continue

    if indicator_mod is None:
        raise RuntimeError(
            "Neither AyatanaAppIndicator3 nor AppIndicator3 is installed. "
            "Install gir1.2-ayatanaappindicator3-0.1."
        )
    return Gtk, GLib, indicator_mod


class TrayApp:
    """System tray controller for starting, stopping, and opening agent-ctl."""

    def __init__(self, gtk, glib, app_indicator):
        self.Gtk = gtk
        self.GLib = glib
        self.AppIndicator = app_indicator
        self.host, self.port = get_server_config()
        self.url = build_dashboard_url(self.host, self.port)
        self._proc: subprocess.Popen | None = None
        self._lock = threading.Lock()

        self.indicator = self.AppIndicator.Indicator.new(
            APP_ID,
            "utilities-terminal",
            self.AppIndicator.IndicatorCategory.APPLICATION_STATUS,
        )
        self.indicator.set_status(self.AppIndicator.IndicatorStatus.ACTIVE)
        self.indicator.set_title("Agent Session Manager")

        self._build_menu()
        self._refresh_status()
        self.GLib.timeout_add_seconds(3, self._refresh_status)

    def _build_menu(self) -> None:
        menu = self.Gtk.Menu()

        self.status_item = self.Gtk.MenuItem(label="Status: Checking...")
        self.status_item.set_sensitive(False)
        menu.append(self.status_item)

        menu.append(self.Gtk.SeparatorMenuItem())

        self.open_item = self.Gtk.MenuItem(label="Open Dashboard")
        self.open_item.connect("activate", self.on_open)
        menu.append(self.open_item)

        self.start_item = self.Gtk.MenuItem(label="Start Server")
        self.start_item.connect("activate", self.on_start)
        menu.append(self.start_item)

        self.stop_item = self.Gtk.MenuItem(label="Stop Server")
        self.stop_item.connect("activate", self.on_stop)
        menu.append(self.stop_item)

        self.restart_item = self.Gtk.MenuItem(label="Restart Server")
        self.restart_item.connect("activate", self.on_restart)
        menu.append(self.restart_item)

        menu.append(self.Gtk.SeparatorMenuItem())

        quit_item = self.Gtk.MenuItem(label="Quit Tray")
        quit_item.connect("activate", self.on_quit)
        menu.append(quit_item)

        menu.show_all()
        self.indicator.set_menu(menu)

    def _is_managed_running(self) -> bool:
        return self._proc is not None and self._proc.poll() is None

    def _refresh_status(self) -> bool:
        managed = self._is_managed_running()
        reachable = is_port_open(self.host, self.port)

        if managed and reachable:
            status_text = f"Status: Running (:{self.port})"
        elif managed:
            status_text = f"Status: Starting (:{self.port})..."
        elif reachable:
            status_text = f"Status: Running external (:{self.port})"
        else:
            status_text = "Status: Stopped"

        self.status_item.set_label(status_text)
        self.start_item.set_sensitive(not managed and not reachable)
        self.stop_item.set_sensitive(managed)
        self.restart_item.set_sensitive(managed)
        return True

    def _start_server_sync(self) -> bool:
        with self._lock:
            if self._is_managed_running() or is_port_open(self.host, self.port):
                return True
            cmd = build_uvicorn_cmd(BASE_DIR, self.host, self.port)
            self._proc = subprocess.Popen(
                cmd,
                cwd=str(BASE_DIR),
                start_new_session=True,
                stdout=subprocess.DEVNULL,
                stderr=subprocess.DEVNULL,
            )

        # run.sh installs the packages on the first start
        deadline = time.monotonic() + (180.0 if cmd[0].endswith("run.sh") else 8.0)
        while time.monotonic() < deadline:
            if is_port_open(self.host, self.port):
                return True
            if self._proc is not None and self._proc.poll() is not None:
                return False
            time.sleep(0.15)
        return is_port_open(self.host, self.port)

    def _stop_server_sync(self) -> None:
        with self._lock:
            proc = self._proc
            self._proc = None
            if proc is None or proc.poll() is not None:
                return
            try:
                os.killpg(os.getpgid(proc.pid), signal.SIGTERM)
                proc.wait(timeout=4)
            except subprocess.TimeoutExpired:
                try:
                    os.killpg(os.getpgid(proc.pid), signal.SIGKILL)
                except OSError:
                    pass
            except OSError:
                pass

    def _run_bg(self, fn) -> None:
        def _worker():
            try:
                fn()
            finally:
                self.GLib.idle_add(self._refresh_status)

        threading.Thread(target=_worker, daemon=True).start()

    def on_open(self, _widget) -> None:
        def _task():
            if not is_port_open(self.host, self.port):
                self._start_server_sync()
            open_url(self.url)

        self._run_bg(_task)

    def on_start(self, _widget) -> None:
        self._run_bg(self._start_server_sync)

    def on_stop(self, _widget) -> None:
        self._run_bg(self._stop_server_sync)

    def on_restart(self, _widget) -> None:
        def _task():
            self._stop_server_sync()
            self._start_server_sync()

        self._run_bg(_task)

    def on_quit(self, _widget=None) -> None:
        self._stop_server_sync()
        self.Gtk.main_quit()


def main() -> int:
    """Start the GNOME/AppIndicator tray icon event loop."""
    gtk, glib, app_indicator = _load_gtk_indicator()
    app = TrayApp(gtk, glib, app_indicator)

    signal.signal(signal.SIGINT, lambda *_: glib.idle_add(app.on_quit))
    signal.signal(signal.SIGTERM, lambda *_: glib.idle_add(app.on_quit))

    gtk.main()
    return 0


if __name__ == "__main__":
    sys.exit(main())
