"""System tray icon for yoraito-sync.

Provides a tray icon with quick actions: sync now, open Excel, open settings,
and quit. Uses pystray (pip install pystray) which works on Windows, Mac, Linux.

Usage:
    from yoraito_sync.gui.tray import TrayIcon
    tray = TrayIcon(daemon_url="http://127.0.0.1:8765")
    tray.run()  # blocks; run in a separate thread
"""

from __future__ import annotations

import threading
import webbrowser
from typing import Callable

try:
    import pystray
    from PIL import Image, ImageDraw
    HAS_TRAY = True
except ImportError:
    HAS_TRAY = False


def _create_icon_image(size: int = 64) -> "Image.Image":
    """Create a simple tray icon image."""
    img = Image.new("RGBA", (size, size), (0, 0, 0, 0))
    draw = ImageDraw.Draw(img)
    # Draw a simple "Y" shape in blue
    draw.ellipse([4, 4, size - 4, size - 4], fill=(67, 97, 238, 255))
    draw.text((size // 2 - 6, size // 2 - 8), "Y", fill=(255, 255, 255, 255))
    return img


class TrayIcon:
    """System tray icon with quick actions."""

    def __init__(self, daemon_url: str = "http://127.0.0.1:8765",
                 on_sync_now: Callable | None = None,
                 on_open_excel: Callable | None = None,
                 on_open_settings: Callable | None = None,
                 on_quit: Callable | None = None):
        self.daemon_url = daemon_url
        self.on_sync_now = on_sync_now
        self.on_open_excel = on_open_excel
        self.on_open_settings = on_open_settings
        self.on_quit = on_quit
        self._icon = None

    def _build_menu(self):
        if not HAS_TRAY:
            return None
        return pystray.Menu(
            pystray.MenuItem("Yoraito Sync", lambda: None, enabled=False),
            pystray.Menu.SEPARATOR,
            pystray.MenuItem("Sync Now", self._sync_now),
            pystray.MenuItem("Open in Excel", self._open_excel),
            pystray.MenuItem("Open Google Sheets", self._open_sheets),
            pystray.Menu.SEPARATOR,
            pystray.MenuItem("Settings", self._open_settings),
            pystray.MenuItem("Open Dashboard", self._open_dashboard),
            pystray.Menu.SEPARATOR,
            pystray.MenuItem("Quit", self._quit),
        )

    def _sync_now(self, icon, item):
        if self.on_sync_now:
            self.on_sync_now()
        else:
            import httpx
            try:
                httpx.post(f"{self.daemon_url}/api/v1/connections/demo/sync", json={"mode": "auto"}, timeout=10)
            except Exception:
                pass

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

    def _open_sheets(self, icon, item):
        webbrowser.open("https://sheets.google.com")

    def _open_settings(self, icon, item):
        if self.on_open_settings:
            self.on_open_settings()
        else:
            webbrowser.open(f"{self.daemon_url}")

    def _open_dashboard(self, icon, item):
        webbrowser.open(f"{self.daemon_url}")

    def _quit(self, icon, item):
        if self.on_quit:
            self.on_quit()
        icon.stop()

    def run(self):
        if not HAS_TRAY:
            print("pystray not available. Install with: pip install pystray Pillow")
            return
        self._icon = pystray.Icon(
            "yoraito-sync",
            _create_icon_image(),
            "Yoraito Sync",
            self._build_menu()
        )
        self._icon.run()

    def run_detached(self):
        """Run the tray icon in a separate thread."""
        if not HAS_TRAY:
            return
        thread = threading.Thread(target=self.run, daemon=True)
        thread.start()
        return thread

    def update_status(self, text: str):
        """Update the tray icon tooltip."""
        if self._icon:
            self._icon.title = f"Yoraito Sync — {text}"

    def notify(self, title: str, message: str):
        """Show a notification."""
        if self._icon:
            self._icon.notify(message, title)
