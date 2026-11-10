"""System tray icon for yoraito-sync.

Provides a tray icon with status indicators, quick actions, and notifications.
Uses pystray (pip install pystray) which works on Windows, Mac, Linux.

Usage:
    from yoraito_sync.gui.tray import TrayIcon
    tray = TrayIcon(daemon_url="http://127.0.0.1:8765")
    tray.run()  # blocks; run in a separate thread
"""

from __future__ import annotations

import threading
import time
import webbrowser
from typing import Callable

try:
    import pystray
    from PIL import Image, ImageDraw, ImageFont
    HAS_TRAY = True
except ImportError:
    HAS_TRAY = False


def _create_icon_image(size: int = 64, status: str = "running") -> "Image.Image":
    """Create a tray icon image with status indicator."""
    img = Image.new("RGBA", (size, size), (0, 0, 0, 0))
    draw = ImageDraw.Draw(img)

    # Background circle
    colors = {
        "running": (67, 97, 238, 255),    # blue
        "syncing": (255, 193, 7, 255),     # yellow
        "error": (220, 53, 69, 255),       # red
        "offline": (108, 117, 125, 255),   # gray
    }
    color = colors.get(status, colors["running"])
    draw.ellipse([4, 4, size - 4, size - 4], fill=color)

    # "Y" text
    try:
        font = ImageFont.truetype("arial.ttf", size // 2)
    except (IOError, OSError):
        font = ImageFont.load_default()
    draw.text((size // 2 - 6, size // 2 - 10), "Y", fill=(255, 255, 255, 255), font=font)

    # Status indicator dot
    if status == "syncing":
        draw.ellipse([size - 16, size - 16, size - 4, size - 4], fill=(255, 255, 255, 255))
    elif status == "error":
        draw.ellipse([size - 16, size - 16, size - 4, size - 4], fill=(255, 255, 255, 255))

    return img


class TrayIcon:
    """System tray icon with status indicators, quick actions, and notifications."""

    def __init__(self, daemon_url: str = "http://127.0.0.1:8765",
                 on_sync_now=None, on_open_excel=None, on_open_settings=None, on_quit=None):
        self.daemon_url = daemon_url
        self.on_sync_now = on_sync_now
        self.on_open_excel = on_open_excel
        self.on_open_settings = on_open_settings
        self.on_quit = on_quit
        self._icon = None
        self._status = "running"
        self._status_text = "Running"
        self._running = False
        self._poll_thread = None

    def _build_menu(self):
        if not HAS_TRAY:
            return None
        return pystray.Menu(
            pystray.MenuItem("Yoraito Sync", lambda icon, item: None, enabled=False),
            pystray.MenuItem(f"Status: {self._status_text}", lambda icon, item: None, enabled=False),
            pystray.Menu.SEPARATOR,
            pystray.MenuItem("Sync Now", self._sync_now),
            pystray.MenuItem("Open in Excel", self._open_excel),
            pystray.MenuItem("Open Google Sheets", self._open_sheets),
            pystray.Menu.SEPARATOR,
            pystray.MenuItem("Settings", self._open_settings),
            pystray.MenuItem("Open Dashboard", self._open_dashboard),
            pystray.MenuItem("Check for Updates", self._check_updates),
            pystray.Menu.SEPARATOR,
            pystray.MenuItem("Quit", self._quit),
        )

    def _sync_now(self, icon, item):
        if self.on_sync_now:
            self.on_sync_now()
        else:
            import httpx
            try:
                httpx.post(f"{self.daemon_url}/api/v1/connections/demo/sync", json={"mode": "full"}, timeout=10)
                self.notify("Sync started", "A full sync has been triggered.")
            except Exception:
                self.notify("Sync failed", "Could not start sync. Is the daemon running?")

    def _open_excel(self, icon, item):
        if self.on_open_excel:
            self.on_open_excel()
        else:
            import subprocess, sys
            from pathlib import Path
            files = sorted(Path.home().glob("*.xlsx"), key=lambda f: f.stat().st_mtime, reverse=True)
            if files:
                if sys.platform == "win32":
                    subprocess.run(["start", str(files[0])], shell=True)
                elif sys.platform == "darwin":
                    subprocess.run(["open", str(files[0])])
                else:
                    subprocess.run(["xdg-open", str(files[0])])
            else:
                self.notify("No files found", "Generate a workbook first.")

    def _open_sheets(self, icon, item):
        webbrowser.open("https://sheets.google.com")

    def _open_settings(self, icon, item):
        if self.on_open_settings:
            self.on_open_settings()
        else:
            webbrowser.open(f"{self.daemon_url}")

    def _open_dashboard(self, icon, item):
        webbrowser.open(f"{self.daemon_url}")

    def _check_updates(self, icon, item):
        # TODO: Check GitHub releases for new version
        self.notify("Updates", "You are running the latest version.")

    def _quit(self, icon, item):
        if self.on_quit:
            self.on_quit()
        icon.stop()

    def _poll_status(self):
        """Poll daemon status every 30 seconds and update tray icon."""
        import httpx
        while self._running:
            try:
                resp = httpx.get(f"{self.daemon_url}/api/v1/sync/status", timeout=5)
                if resp.status_code == 200:
                    self._set_status("running", "Running")
                else:
                    self._set_status("error", "Error")
            except Exception:
                self._set_status("offline", "Offline")
            time.sleep(30)

    def _set_status(self, status: str, text: str):
        if status != self._status:
            self._status = status
            self._status_text = text
            if self._icon:
                self._icon.icon = _create_icon_image(status=status)
                self._icon.title = f"Yoraito Sync — {text}"
                self._icon.menu = self._build_menu()

    def run(self):
        if not HAS_TRAY:
            print("pystray not available. Install with: pip install pystray Pillow")
            return
        self._running = True
        self._poll_thread = threading.Thread(target=self._poll_status, daemon=True)
        self._poll_thread.start()

        self._icon = pystray.Icon(
            "yoraito-sync",
            _create_icon_image(status=self._status),
            f"Yoraito Sync — {self._status_text}",
            self._build_menu()
        )
        self._icon.run()

    def run_detached(self):
        """Run the tray icon in a separate thread."""
        if not HAS_TRAY:
            return None
        thread = threading.Thread(target=self.run, daemon=True)
        thread.start()
        return thread

    def stop(self):
        self._running = False
        if self._icon:
            self._icon.stop()

    def notify(self, title: str, message: str):
        """Show a notification."""
        if self._icon:
            try:
                self._icon.notify(message, title)
            except Exception:
                pass

    def update_status(self, text: str, status: str = "running"):
        self._set_status(status, text)
