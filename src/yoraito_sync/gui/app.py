"""The yoraito-sync window, for people who never open a terminal.

It uses the daemon that is already running on the configured port, or starts
one in this process, then shows the companies the daemon holds and runs the
main actions: connect QuickBooks or Google, sync, build an Excel template
workbook, push the trial balance to Google Sheets. On Windows, closing the
window keeps the app in the tray; Quit in the tray menu ends it.

    yoraito-sync gui        (or yoraito-sync-gui, or the installed yoraito-sync.exe)
"""

from __future__ import annotations

import os
import queue
import sys
import threading
import time
import tkinter as tk
import webbrowser
from datetime import datetime
from pathlib import Path
from tkinter import filedialog, messagebox, simpledialog, ttk

from yoraito_core.paths import app_dir, storage_root
from yoraito_core.secretstore import SecretStore
from yoraito_core.storage import SnapshotStore

from .. import APP, __version__, templates
from ..settings import Settings, SettingsError
from .api import DaemonApi, default_secrets, open_path

ALL_TEMPLATES = "All templates"
REFRESH_MS = 30_000
TITLE = "Yoraito Sync"


def load_settings() -> tuple[Settings | None, str]:
    """The settings, or why they cannot be read, for a dialog rather than a traceback."""
    try:
        return Settings.load(), ""
    except SettingsError as exc:
        return None, str(exc)


class YoraitoSyncGUI:
    def __init__(self, root: tk.Tk, secrets: SecretStore, settings: Settings | None = None) -> None:
        self.root = root
        self.settings = settings or Settings.load()
        self.secrets = secrets
        self.api = DaemonApi(self.settings, secrets)
        self.tray = None
        self.last_workbook: Path | None = None
        self._companies: dict[str, str] = {}  # label in the picker -> tenant id
        self._status: dict[str, dict] = {}    # tenant id -> /api/v1/sync/status entry
        self._templates = {t.title: t.id for t in templates.TEMPLATES.values()}
        self._jobs: queue.Queue = queue.Queue()
        self._closing = False
        self._told_about_tray = False

        root.title(TITLE)
        root.resizable(False, False)
        root.protocol("WM_DELETE_WINDOW", self._close)
        self._build_ui()
        self._pump()
        self._start_tray()
        self._start_daemon()

    # -- layout -------------------------------------------------------------------

    def _build_ui(self) -> None:
        header = ttk.Frame(self.root, padding=10)
        header.pack(fill=tk.X)
        ttk.Label(header, text=TITLE, font=("Helvetica", 18, "bold")).pack(side=tk.LEFT)
        self.status_label = ttk.Label(header, text="Starting...", foreground="gray")
        self.status_label.pack(side=tk.RIGHT)
        ttk.Separator(self.root, orient=tk.HORIZONTAL).pack(fill=tk.X)

        content = ttk.Frame(self.root, padding=(20, 10))
        content.pack(fill=tk.BOTH, expand=True)

        company = self._section(content, "Company")
        self.company_var = tk.StringVar()
        self.company_combo = ttk.Combobox(company, textvariable=self.company_var, state="readonly", width=42)
        self.company_combo.pack(side=tk.LEFT, fill=tk.X, expand=True, padx=(0, 5))
        self.company_combo.bind("<<ComboboxSelected>>", lambda _event: self._show_sync_status())
        ttk.Button(company, text="Load demo company", command=self._load_demo).pack(side=tk.RIGHT)

        connect = self._section(content, "Connections")
        self.conn_status = ttk.Label(connect, text="Checking...", foreground="gray")
        self.conn_status.pack(side=tk.LEFT)
        ttk.Button(connect, text="Connect Google", command=self._connect_google).pack(side=tk.RIGHT)
        ttk.Button(connect, text="Connect QuickBooks", command=self._connect_qbo).pack(side=tk.RIGHT, padx=(0, 5))

        sync = self._section(content, "Sync")
        self.sync_status = ttk.Label(sync, text="", foreground="gray", wraplength=380)
        self.sync_status.pack(side=tk.LEFT)
        ttk.Button(sync, text="Sync now", command=self._sync_now).pack(side=tk.RIGHT)

        excel = self._section(content, "Excel (Power Query template workbook)")
        row = ttk.Frame(excel)
        row.pack(fill=tk.X)
        self.template_var = tk.StringVar(value=ALL_TEMPLATES)
        ttk.Combobox(row, textvariable=self.template_var, state="readonly",
                     values=[ALL_TEMPLATES, *self._templates]).pack(side=tk.LEFT, fill=tk.X, expand=True, padx=(0, 5))
        ttk.Button(row, text="Open workbook", command=self._open_excel).pack(side=tk.RIGHT)
        ttk.Button(row, text="Generate workbook", command=self._generate_excel).pack(side=tk.RIGHT, padx=(0, 5))
        self.excel_status = ttk.Label(excel, text="", foreground="gray")
        self.excel_status.pack(anchor=tk.W, pady=(5, 0))

        sheets = self._section(content, "Google Sheets")
        ttk.Label(sheets, text="Writes the latest trial balance to a spreadsheet.",
                  foreground="gray").pack(side=tk.LEFT)
        ttk.Button(sheets, text="Push to Google Sheets", command=self._push_sheets).pack(side=tk.RIGHT)

        footer = ttk.Frame(self.root, padding=10)
        footer.pack(fill=tk.X, side=tk.BOTTOM)
        ttk.Label(footer, text=f"yoraito-sync {__version__}", foreground="gray",
                  font=("Helvetica", 9)).pack(side=tk.LEFT)
        ttk.Button(footer, text="Settings", command=self._open_settings).pack(side=tk.RIGHT)

    @staticmethod
    def _section(parent: tk.Misc, title: str) -> ttk.LabelFrame:
        frame = ttk.LabelFrame(parent, text=title, padding=10)
        frame.pack(fill=tk.X, pady=(0, 10))
        return frame

    # -- threads -----------------------------------------------------------------------

    def _on_main(self, fn) -> None:
        """Run ``fn`` on the Tk thread. Safe from any thread; Tk itself is not."""
        self._jobs.put(fn)

    def _pump(self) -> None:
        try:
            while not self._closing:
                try:
                    fn = self._jobs.get_nowait()
                except queue.Empty:
                    return
                fn()
        finally:
            if not self._closing:
                self.root.after(100, self._pump)

    def _background(self, what: str, work, done=None, on_error=None) -> None:
        """Run ``work()`` off the Tk thread, then ``done(result)`` on it. Errors reach the
        user through ``on_error`` (a dialog by default), with the install key taken out."""
        def run():
            try:
                result = work()
            except Exception as exc:
                message = f"{what}: {self.api.safe_message(exc)}"
                self._on_main(lambda: (on_error or self._error)(message))
                return
            if done is not None:
                self._on_main(lambda: done(result))
        threading.Thread(target=run, daemon=True).start()

    def _error(self, message: str) -> None:
        messagebox.showerror(TITLE, message, parent=self.root)

    def _set_status(self, text: str, color: str) -> None:
        self.status_label.config(text=text, foreground=color)

    # -- daemon and tray -------------------------------------------------------------

    def _start_daemon(self) -> None:
        """Use a daemon already on the port (``yoraito-sync serve``, or another window), or start one here."""
        port = self.settings.port

        def run():
            if not self.api.running():
                from ..daemon import serve

                failed: list[BaseException] = []

                def serve_here():
                    try:
                        serve(self.settings, self.secrets)
                    except BaseException as exc:  # uvicorn raises SystemExit when the port is taken
                        failed.append(exc)

                threading.Thread(target=serve_here, daemon=True).start()
                deadline = time.monotonic() + 30
                while not self.api.running():
                    if failed or time.monotonic() > deadline:
                        self._on_main(lambda: self._set_status(f"Could not start on port {port}", "red"))
                        self._on_main(lambda: self._error(
                            f"yoraito-sync could not start on port {port}. Another program may be using it; "
                            f"set another port in settings.json and start again."))
                        return
                    time.sleep(0.3)
            if self.tray is not None:
                self.tray.refresh_status()  # rather than wait for its next poll
            self._on_main(lambda: self._set_status("Running", "green"))
            self._on_main(self._tick)

        threading.Thread(target=run, daemon=True).start()

    def _start_tray(self) -> None:
        # The installer is for Windows. pystray needs the main thread on macOS, which Tk has,
        # and a Linux desktop may have no tray to come back from after the window closes.
        if sys.platform != "win32":
            return
        from .tray import HAS_TRAY, TrayIcon

        if not HAS_TRAY:
            return
        self.tray = TrayIcon(self.api,
                             on_show=lambda: self._on_main(self._show),
                             on_open_excel=lambda: self._on_main(self._open_excel),
                             on_open_settings=lambda: self._on_main(self._open_settings),
                             on_quit=lambda: self._on_main(self._quit))
        self.tray.run_detached()

    def _show(self) -> None:
        self.root.deiconify()
        self.root.lift()
        self.root.focus_force()

    def _close(self) -> None:
        if self.tray is None or not self.tray.alive:
            self._quit()
            return
        self.root.withdraw()
        if not self._told_about_tray:
            self._told_about_tray = True
            self.tray.notify(TITLE, "Still running and syncing in the background. Quit from the tray icon.")

    def _quit(self) -> None:
        self._closing = True
        if self.tray is not None:
            self.tray.stop()
        self.root.destroy()

    # -- companies and status ------------------------------------------------------------

    def _tick(self) -> None:
        if self._closing:
            return
        self._refresh()
        self.root.after(REFRESH_MS, self._tick)

    def _refresh(self) -> None:
        self._background("Could not read the companies",
                         lambda: (self.api.companies(), self.api.sync_status()),
                         self._show_companies, on_error=self._refresh_failed)

    def _refresh_failed(self, message: str) -> None:
        self._set_status("Not reachable", "red")
        self.sync_status.config(text=message, foreground="red")

    def _show_companies(self, result) -> None:
        companies, status = result
        current = self._tenant()
        self._companies = {(f"{c['name']} ({c['tenant_id']})" if c["name"] else c["tenant_id"]): c["tenant_id"]
                           for c in companies}
        labels = list(self._companies)
        self.company_combo["values"] = labels
        keep = next((label for label, tenant in self._companies.items() if tenant == current),
                    labels[0] if labels else "")
        self.company_var.set(keep)
        connected = sum(1 for c in companies if c["connected"])
        self.conn_status.config(
            text=f"{connected} {'company' if connected == 1 else 'companies'} connected" if connected
            else "No company connected yet",
            foreground="green" if connected else "gray")
        self._status = {c["tenant_id"]: c for c in status.get("companies", [])}
        self._show_sync_status()
        self._set_status("Running", "green")

    def _show_sync_status(self) -> None:
        tenant = self._tenant()
        entry = self._status.get(tenant) if tenant else None
        if tenant is None:
            text = "Connect QuickBooks, or load the demo company."
        elif entry is None:
            text = "Not connected, so it does not sync."
        elif entry.get("running"):
            text = "Syncing..."
        elif entry.get("last_sync"):
            last = entry["last_sync"]
            when = last.get("finished_at") or last.get("started_at") or ""
            try:
                when = datetime.fromisoformat(when).astimezone().strftime("%d %b %Y %H:%M")
            except ValueError:
                pass
            text = f"Last sync {when}: " + ("done" if last.get("ok") else f"failed. {last.get('error', '')}".strip())
        else:
            text = "Not synced yet."
        self.sync_status.config(text=text, foreground="gray")

    def _tenant(self) -> str | None:
        return self._companies.get(self.company_var.get())

    def _need_tenant(self) -> str | None:
        tenant = self._tenant()
        if tenant is None:
            messagebox.showinfo(TITLE, "There is no company yet. Connect QuickBooks, or load the demo company.",
                                parent=self.root)
        return tenant

    # -- actions ---------------------------------------------------------------------------

    def _connect_qbo(self) -> None:
        self._background("Could not start the QuickBooks login", self.api.connect_qbo, self._login_opened)

    def _connect_google(self) -> None:
        self._background("Could not start the Google login", self.api.connect_google, self._login_opened)

    def _login_opened(self, url: str) -> None:
        webbrowser.open(url)
        messagebox.showinfo(TITLE, "Finish the login in your browser, then come back here.", parent=self.root)

    def _load_demo(self) -> None:
        def work():
            from ..demo import load_demo

            return load_demo(SnapshotStore(storage_root()))

        self._background("Could not load the demo company", work, lambda _result: self._refresh())

    def _sync_now(self) -> None:
        tenant = self._need_tenant()
        if tenant is None:
            return

        def started(_result):
            self.sync_status.config(text="Syncing...", foreground="blue")
            self.root.after(5000, self._refresh)

        self._background("Could not start the sync", lambda: self.api.sync(tenant), started)

    def _generate_excel(self) -> None:
        tenant = self._need_tenant()
        if tenant is None:
            return
        choice = self.template_var.get()
        template_id = None if choice == ALL_TEMPLATES else self._templates[choice]
        # Which templates have data comes first: a single one without data is refused, and "All templates"
        # leaves out the ones without, before Excel starts.
        self._background("Could not build the workbook", lambda: self.api.plan_workbook(tenant, template_id),
                         lambda plan: self._save_workbook(tenant, *plan))

    def _save_workbook(self, tenant: str, ids: list[str], skipped: list[dict]) -> None:
        out = filedialog.asksaveasfilename(parent=self.root, title="Save the workbook as",
                                           defaultextension=".xlsx", initialfile=f"Yoraito-{tenant}.xlsx",
                                           filetypes=[("Excel workbook", "*.xlsx")], confirmoverwrite=False)
        if not out:
            return
        if Path(out).exists():
            self._error("That file already exists. Choose a new name; the builder never writes over a file.")
            return
        self.excel_status.config(text="Excel is building the workbook. This can take a minute.")

        def failed(message):
            self.excel_status.config(text="")
            self._error(message)

        self._background("Could not build the workbook", lambda: self.api.build_workbook(tenant, ids, out),
                         lambda result: self._workbook_built(result, skipped), on_error=failed)

    def _workbook_built(self, result: dict, skipped: list[dict] | None = None) -> None:
        self.last_workbook = Path(result["out"])
        self.excel_status.config(text=f"Saved {self.last_workbook}" + (f". Skipped {len(skipped)} without data."
                                                                        if skipped else ""))
        note = "".join(f"  {t['title']}: {t['reason']}\n" for t in skipped or [])
        if note:
            note = f"Left out, because the company has no data for them:\n{note}\n"
        if messagebox.askyesno(TITLE, f"Saved {self.last_workbook.name}.\n\n{note}Open it in Excel now?",
                               parent=self.root):
            self._open(self.last_workbook)

    def _open_excel(self) -> None:
        path = self.last_workbook if self.last_workbook and self.last_workbook.exists() else None
        if path is None:
            self._show()
            chosen = filedialog.askopenfilename(parent=self.root, title="Open a workbook",
                                                filetypes=[("Excel workbook", "*.xlsx")])
            if not chosen:
                return
            path = Path(chosen)
        self._open(path)

    def _open(self, path: Path) -> None:
        try:
            open_path(path)
        except OSError as exc:
            self._error(f"Could not open {path.name}: {self.api.safe_message(exc)}")

    def _push_sheets(self) -> None:
        tenant = self._need_tenant()
        if tenant is None:
            return
        target = simpledialog.askstring(
            "Push to Google Sheets",
            "Leave this empty to update the spreadsheet chosen with\n"
            "`yoraito-sync sheets pick` (or create a new one if none was chosen),\n"
            "or paste the link of one Yoraito Sync created before to update it.",
            parent=self.root)
        if target is None:
            return
        self._background("Could not push to Google Sheets", lambda: self.api.push_sheets(tenant, target),
                         self._pushed)

    def _pushed(self, result: dict) -> None:
        if messagebox.askyesno(TITLE, f"Wrote {result['rows']} rows. Open the spreadsheet?", parent=self.root):
            webbrowser.open(result["url"])

    def _open_settings(self) -> None:
        self._show()
        path = app_dir(APP) / "settings.json"
        if not path.exists():
            Settings().save()  # the defaults, so there is a file to edit
        if messagebox.askyesno(TITLE, f"Settings are in {path}.\nRestart Yoraito Sync after you change them.\n\n"
                                      f"Open the folder?", parent=self.root):
            self._open(path.parent)


def main(secrets: SecretStore | None = None) -> None:
    # A windowed .exe has no stdout or stderr, and uvicorn's log setup calls sys.stdout.isatty().
    for name in ("stdout", "stderr"):
        if getattr(sys, name) is None:
            setattr(sys, name, open(os.devnull, "w", encoding="utf-8"))
    settings, problem = load_settings()
    root = tk.Tk()
    if settings is None:
        root.withdraw()
        messagebox.showerror(TITLE, f"Yoraito Sync cannot start: {problem}", parent=root)
        root.destroy()
        return
    YoraitoSyncGUI(root, secrets or default_secrets(), settings)
    root.mainloop()


if __name__ == "__main__":
    main()
