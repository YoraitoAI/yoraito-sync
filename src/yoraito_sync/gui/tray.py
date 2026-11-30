"""The tray icon: the daemon's status every 30 seconds, and quick actions.

Needs the ``gui`` extra (pystray and Pillow). Every daemon call goes through
:class:`~yoraito_sync.gui.api.DaemonApi`, so it carries the install key.

    tray = TrayIcon(DaemonApi(settings, secrets))
    tray.run()  # blocks; run_detached() runs it on its own thread
"""

from __future__ import annotations

import threading
import webbrowser
from collections.abc import Callable

from yoraito_core.paths import app_dir

from .. import APP
from .api import DaemonApi, DaemonError, open_path

try:
    import pystray
    from PIL import Image, ImageDraw, ImageFont
    HAS_TRAY = True
except Exception:  # noqa: BLE001
    # Not only ImportError: on Linux, pystray picks its X11 backend at import and raises
    # Xlib.error.DisplayNameError when there is no display (a server, CI). No tray then.
    HAS_TRAY = False

POLL_SECONDS = 30


def _create_icon_image(size: int = 64, status: str = "running") -> "Image.Image":
    """A tray icon image with a status colour."""
    img = Image.new("RGBA", (size, size), (0, 0, 0, 0))
    draw = ImageDraw.Draw(img)

    colors = {
        "running": (67, 97, 238, 255),    # blue
        "syncing": (255, 193, 7, 255),     # yellow
        "error": (220, 53, 69, 255),       # red
        "offline": (108, 117, 125, 255),   # gray
    }
    draw.ellipse([4, 4, size - 4, size - 4], fill=colors.get(status, colors["running"]))

    try:
        font = ImageFont.truetype("arial.ttf", size // 2)
    except (IOError, OSError):
        font = ImageFont.load_default()
    draw.text((size // 2 - 6, size // 2 - 10), "Y", fill=(255, 255, 255, 255), font=font)

    if status in ("syncing", "error"):
        draw.ellipse([size - 16, size - 16, size - 4, size - 4], fill=(255, 255, 255, 255))
    return img


class TrayIcon:
    """The window passes callbacks for what it shows itself; without them the tray works alone."""

    def __init__(self, api: DaemonApi, *, on_show: Callable[[], None] | None = None,
                 on_open_excel: Callable[[], None] | None = None,
                 on_open_settings: Callable[[], None] | None = None,
                 on_add_company: Callable[[], None] | None = None,
                 on_quit: Callable[[], None] | None = None) -> None:
        self.api = api
        self.on_show = on_show
        self.on_open_excel = on_open_excel
        self.on_open_settings = on_open_settings
        self.on_add_company = on_add_company
        self.on_quit = on_quit
        self._icon = None
        self._status = "running"
        self._status_text = "Starting"
        self._stop = threading.Event()

    def _build_menu(self):
        if not HAS_TRAY:
            return None
        Item = pystray.MenuItem
        items = [Item("Open Yoraito Sync", self._show, default=True) if self.on_show
                 else Item("Yoraito Sync", None, enabled=False),
                 Item(f"Status: {self._status_text}", None, enabled=False),
                 pystray.Menu.SEPARATOR,
                 Item("Sync all companies", self._sync_all)]
        if self.on_add_company:
            items.append(Item("Add company...", self._add_company))
        if self.on_open_excel:
            items.append(Item("Open workbook", self._open_excel))
        items += [Item("Open dashboard", self._open_dashboard),
                  Item("Open Google Sheets", self._open_sheets),
                  pystray.Menu.SEPARATOR,
                  Item("Settings", self._open_settings),
                  Item("Quit", self._quit)]
        return pystray.Menu(*items)

    # -- actions (pystray calls these on its own thread) ------------------------------

    def _show(self, icon=None, item=None) -> None:
        if self.on_show:
            self.on_show()

    def _add_company(self, icon=None, item=None) -> None:
        if self.on_add_company:
            self.on_add_company()

    def _sync_all(self, icon=None, item=None) -> None:
        threading.Thread(target=self.sync_all, daemon=True).start()

    def sync_all(self) -> None:
        """Start a sync for every connected company and say what happened."""
        try:
            started, busy = self.api.sync_all()
        except Exception as exc:
            self.notify("Sync failed", self.api.safe_message(exc))
            return
        if started:
            self.notify("Sync started", f"Syncing {len(started)} {'company' if len(started) == 1 else 'companies'}.")
        elif busy:
            self.notify("Already syncing", "Every connected company is syncing now.")
        else:
            self.notify("Nothing to sync", "No company is connected yet.")
        self.refresh_status()

    def _open_excel(self, icon=None, item=None) -> None:
        if self.on_open_excel:
            self.on_open_excel()

    def _open_dashboard(self, icon=None, item=None) -> None:
        def run():
            try:
                webbrowser.open(self.api.session_url())
            except Exception as exc:
                self.notify("Could not open the dashboard", self.api.safe_message(exc))
        threading.Thread(target=run, daemon=True).start()

    def _open_sheets(self, icon=None, item=None) -> None:
        webbrowser.open("https://sheets.google.com")

    def _open_settings(self, icon=None, item=None) -> None:
        if self.on_open_settings:
            self.on_open_settings()
        else:
            open_path(app_dir(APP))  # the folder with settings.json

    def _quit(self, icon=None, item=None) -> None:
        self.stop()
        if self.on_quit:
            self.on_quit()

    # -- status ------------------------------------------------------------------------

    def refresh_status(self) -> None:
        try:
            status = self.api.sync_status()
        except DaemonError as exc:
            if exc.status == 0:
                self._set_status("offline", "Not running")
            else:
                self._set_status("error", "Error")
            return
        companies = status.get("companies", [])
        if any(c.get("running") for c in companies):
            self._set_status("syncing", "Syncing")
        elif any(c.get("last_sync") and not c["last_sync"].get("ok") for c in companies):
            self._set_status("error", "Last sync failed")
        else:
            self._set_status("running", "Running")

    def _poll_status(self) -> None:
        while not self._stop.is_set():
            self.refresh_status()
            self._stop.wait(POLL_SECONDS)

    def _set_status(self, status: str, text: str) -> None:
        if (status, text) == (self._status, self._status_text):
            return
        self._status, self._status_text = status, text
        if self._icon:
            self._icon.icon = _create_icon_image(status=status)
            self._icon.title = f"Yoraito Sync: {text}"
            self._icon.menu = self._build_menu()

    # -- life cycle ----------------------------------------------------------------------

    def run(self) -> None:
        if not HAS_TRAY:
            return
        self._icon = pystray.Icon("yoraito-sync", _create_icon_image(status=self._status),
                                  f"Yoraito Sync: {self._status_text}", self._build_menu())
        threading.Thread(target=self._poll_status, daemon=True).start()
        self._icon.run()

    def run_detached(self) -> threading.Thread | None:
        """Run the tray icon on its own thread."""
        if not HAS_TRAY:
            return None
        thread = threading.Thread(target=self.run, daemon=True)
        thread.start()
        return thread

    @property
    def alive(self) -> bool:
        """True while the icon is in the tray, so a hidden window can be brought back."""
        return self._icon is not None and bool(getattr(self._icon, "visible", False)) and not self._stop.is_set()

    def stop(self) -> None:
        if self._stop.is_set():
            return
        self._stop.set()
        if self._icon:
            self._icon.stop()

    def notify(self, title: str, message: str) -> None:
        if self._icon:
            try:
                self._icon.notify(message, title)
            except Exception:  # some Linux trays have no notifications
                pass
