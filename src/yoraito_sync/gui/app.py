"""The yoraito-sync window, for people who never open a terminal.

It uses the daemon that is already running on the configured port, or starts one in this
process, then shows the companies and consolidation groups the daemon holds and covers
what an accountant needs without a command line: connect any of the six accounting
systems, Google and Microsoft; sync (normal or full) and read the sync log; build an
Excel template workbook; push to Google Sheets (into a spreadsheet chosen with Google's
file picker) and to Excel for the web; show or replace the install key; set up an AI
assistant. An administrator enters app keys and settings in the Settings dialog instead
of running ``set-app`` commands or editing settings.json.

On Windows, closing the window keeps the app in the tray; Quit in the tray menu ends it.
A second start brings this window forward instead of opening another (:mod:`.instance`).
Every daemon call goes through :class:`~.api.DaemonApi`, off the Tk thread.

    yoraito-sync gui        (or yoraito-sync-gui, or the installed yoraito-sync.exe)
"""

from __future__ import annotations

import json
import os
import queue
import sys
import threading
import time
import tkinter as tk
import webbrowser
from pathlib import Path
from tkinter import filedialog, messagebox, simpledialog, ttk

from yoraito_core.paths import app_dir, storage_root
from yoraito_core.secretstore import SecretStore
from yoraito_core.storage import SnapshotStore

from .. import APP, __version__, systems, templates
from ..settings import Settings, SettingsError
from .api import (CONNECT_SYSTEMS, DaemonApi, DaemonError, check_app_keys, check_settings, company_label,
                  default_secrets, describe_push, describe_sync, describe_target, is_group, local_time, open_path)
from .instance import SingleInstance

ALL_TEMPLATES = "All templates"
REFRESH_MS = 30_000
POLL_MS = 2_000
PUSH_TIMEOUT_S = 3600
PICKER_WAIT_S = 300
TITLE = "Yoraito Sync"
MUTED = "#5A6274"  # secondary text: the Yoraito Labs ink, lightened (5.8:1 on paper)
ASSETS = Path(__file__).resolve().parent / "assets"


def _asset_image(name: str) -> "tk.PhotoImage | None":
    """A PNG from gui/assets as a Tk image, or None (a missing file or a Tk without PNG keeps the window working)."""
    try:
        return tk.PhotoImage(file=str(ASSETS / name))
    except (tk.TclError, OSError):
        return None
WRAP = 520
NO_COMPANY_HINT = ("No company yet. Click Add company... to connect QuickBooks Online, Xero, Zoho Books, "
                   "TallyPrime, NetSuite or Sage Accounting, or load the demo company.")

CONNECT_HINTS = {
    "quickbooks": "Opens the Intuit sign-in in your browser. Sign in and choose the company. Click Connect again "
                  "for each further company. The login method is the one set in Settings.",
    "xero": "Opens the Xero sign-in in your browser. Tick the organisations to connect.",
    "zoho": "Opens the Zoho sign-in in your browser. Every Zoho Books organisation of that login is connected.",
    "tally": "No sign-in. TallyPrime must be running, with the company open (Company > Select), on this computer "
             "or on a PC in the office.",
    "netsuite": "Opens the NetSuite sign-in in your browser. Each subsidiary becomes its own company.",
    "sage": "Opens the Sage sign-in in your browser. Every business of that login is connected.",
}
QBO_MODES = [("", "Whichever is set up (hosted first)"), ("hosted", "Hosted login (Yoraito's Intuit app)"),
             ("byo", "Your firm's own Intuit app")]
QBO_ENVIRONMENTS = [("production", "Production"), ("sandbox", "Sandbox (Intuit developer test company)")]


def load_settings() -> tuple[Settings | None, str]:
    """The settings, or why they cannot be read, for a dialog rather than a traceback."""
    try:
        return Settings.load(), ""
    except SettingsError as exc:
        return None, str(exc)


class YoraitoSyncGUI:
    def __init__(self, root: tk.Tk, secrets: SecretStore, settings: Settings | None = None,
                 instance: SingleInstance | None = None) -> None:
        self.root = root
        self.settings = settings or Settings.load()
        self.secrets = secrets
        self.api = DaemonApi(self.settings, secrets)
        self.instance = instance
        self.tray = None
        self.last_workbook: Path | None = None
        self._companies: dict[str, str] = {}  # label in the picker -> tenant id
        self._kinds: dict[str, str] = {}      # tenant id -> "company" or "group"
        self._status: dict[str, dict] = {}    # tenant id -> /api/v1/sync/status entry
        self._pushing: set[str] = set()       # companies whose Excel for the web push this window follows
        self._templates = {t.title: t.id for t in templates.TEMPLATES.values()}
        self._jobs: queue.Queue = queue.Queue()
        self._closing = False
        self._told_about_tray = False

        root.title(TITLE)
        self._icon = _asset_image("icon-64.png")
        if self._icon is not None:
            root.iconphoto(True, self._icon)
        root.resizable(False, False)
        root.protocol("WM_DELETE_WINDOW", self._close)
        self._build_ui()
        self._pump()
        self._start_tray()
        self._start_daemon()
        if instance is not None:
            instance.listen(lambda: self._on_main(self._show))

    # -- layout -------------------------------------------------------------------

    def _build_ui(self) -> None:
        header = ttk.Frame(self.root, padding=10)
        header.pack(fill=tk.X)
        # The "sync" lockup (Yoraito Labs lockups v2); the plain title where the image cannot be read.
        self._lockup = _asset_image("sync-lockup.png")
        if self._lockup is not None:
            ttk.Label(header, image=self._lockup, text=TITLE).pack(side=tk.LEFT)
        else:
            ttk.Label(header, text=TITLE, font=("Helvetica", 18, "bold")).pack(side=tk.LEFT)
        self.status_label = ttk.Label(header, text="Starting...", foreground=MUTED)
        self.status_label.pack(side=tk.RIGHT)
        ttk.Separator(self.root, orient=tk.HORIZONTAL).pack(fill=tk.X)

        content = ttk.Frame(self.root, padding=(20, 10))
        content.pack(fill=tk.BOTH, expand=True)

        company = self._section(content, "Company")
        self.company_var = tk.StringVar()
        self.company_combo = ttk.Combobox(company, textvariable=self.company_var, state="readonly", width=52)
        self.company_combo.pack(side=tk.LEFT, fill=tk.X, expand=True, padx=(0, 5))
        self.company_combo.bind("<<ComboboxSelected>>", lambda _event: self._company_changed())
        ttk.Button(company, text="Load demo company", command=self._load_demo).pack(side=tk.RIGHT)
        ttk.Button(company, text="Remove...", command=self._remove_company).pack(side=tk.RIGHT, padx=(0, 5))
        # The same dialog as Connect... below: adding a company is connecting its accounting system.
        self.add_company_button = ttk.Button(company, text="Add company...", command=self._open_connect)
        self.add_company_button.pack(side=tk.RIGHT, padx=(0, 5))

        connect = self._section(content, "Connections")
        self.conn_status = ttk.Label(connect, text="Checking...", foreground=MUTED)
        self.conn_status.pack(side=tk.LEFT)
        ttk.Button(connect, text="Connect Google", command=self._connect_google).pack(side=tk.RIGHT)
        ttk.Button(connect, text="Connect...", command=self._open_connect).pack(side=tk.RIGHT, padx=(0, 5))

        sync = self._section(content, "Sync")
        self.sync_status = ttk.Label(sync, text="", foreground=MUTED, wraplength=WRAP, justify=tk.LEFT)
        self.sync_status.pack(anchor=tk.W, fill=tk.X)
        row = self._button_row(sync)
        self.sync_buttons = [
            ttk.Button(row, text="Sync log...", command=self._show_sync_log),
            ttk.Button(row, text="Full sync", command=lambda: self._sync("full")),
            ttk.Button(row, text="Sync now", command=lambda: self._sync("auto")),
        ]
        for i, button in enumerate(self.sync_buttons):
            button.pack(side=tk.RIGHT, padx=(0, 0 if i == 0 else 5))

        excel = self._section(content, "Excel (Power Query template workbook)")
        row = ttk.Frame(excel)
        row.pack(fill=tk.X)
        self.template_var = tk.StringVar(value=ALL_TEMPLATES)
        ttk.Combobox(row, textvariable=self.template_var, state="readonly",
                     values=[ALL_TEMPLATES, *self._templates]).pack(side=tk.LEFT, fill=tk.X, expand=True, padx=(0, 5))
        ttk.Button(row, text="Open workbook", command=self._open_excel).pack(side=tk.RIGHT)
        ttk.Button(row, text="Generate workbook", command=self._generate_excel).pack(side=tk.RIGHT, padx=(0, 5))
        self.excel_status = ttk.Label(excel, text="", foreground=MUTED, wraplength=WRAP, justify=tk.LEFT)
        self.excel_status.pack(anchor=tk.W, pady=(5, 0))

        web = self._section(content, "Excel for the web (OneDrive)")
        self.web_status = ttk.Label(web, text="", foreground=MUTED, wraplength=WRAP, justify=tk.LEFT)
        self.web_status.pack(anchor=tk.W, fill=tk.X)
        row = self._button_row(web)
        ttk.Label(row, text="Pushes the trial balance and the template chosen above.\n"
                            "Needs a work or school Microsoft account.", foreground=MUTED).pack(side=tk.LEFT)
        ttk.Button(row, text="Push to Excel for the web", command=self._push_excel_online).pack(side=tk.RIGHT)
        ttk.Button(row, text="Connect Microsoft", command=self._connect_microsoft).pack(side=tk.RIGHT, padx=(0, 5))

        sheets = self._section(content, "Google Sheets")
        self.sheets_status = ttk.Label(sheets, text="", foreground=MUTED, wraplength=WRAP, justify=tk.LEFT)
        self.sheets_status.pack(anchor=tk.W, fill=tk.X)
        row = self._button_row(sheets)
        ttk.Label(row, text="Writes the latest trial balance to a spreadsheet.", foreground=MUTED).pack(side=tk.LEFT)
        ttk.Button(row, text="Push to Google Sheets", command=self._push_sheets).pack(side=tk.RIGHT)
        ttk.Button(row, text="Choose spreadsheet...", command=self._choose_spreadsheet).pack(side=tk.RIGHT,
                                                                                          padx=(0, 5))

        footer = ttk.Frame(self.root, padding=10)
        footer.pack(fill=tk.X, side=tk.BOTTOM)
        ttk.Label(footer, text=f"yoraito-sync {__version__}", foreground=MUTED,
                  font=("Helvetica", 9)).pack(side=tk.LEFT)
        ttk.Button(footer, text="Settings", command=self._open_settings).pack(side=tk.RIGHT)
        ttk.Button(footer, text="Set up AI assistant...", command=self._open_ai).pack(side=tk.RIGHT, padx=(0, 5))
        ttk.Button(footer, text="Install key...", command=self._open_key).pack(side=tk.RIGHT, padx=(0, 5))

    @staticmethod
    def _section(parent: tk.Misc, title: str) -> ttk.LabelFrame:
        frame = ttk.LabelFrame(parent, text=title, padding=10)
        frame.pack(fill=tk.X, pady=(0, 10))
        return frame

    @staticmethod
    def _button_row(parent: tk.Misc) -> ttk.Frame:
        row = ttk.Frame(parent)
        row.pack(fill=tk.X, pady=(6, 0))
        return row

    def _dialog(self, title: str, modal: bool = True) -> tuple[tk.Toplevel, ttk.Frame]:
        top = tk.Toplevel(self.root)
        top.title(title)
        top.transient(self.root)
        top.resizable(False, False)
        top.bind("<Escape>", lambda _event: top.destroy())
        body = ttk.Frame(top, padding=16)
        body.pack(fill=tk.BOTH, expand=True)
        if modal:
            try:
                top.grab_set()
            except tk.TclError:  # not viewable yet on some window managers
                top.after(100, lambda: top.winfo_exists() and top.grab_set())
        return top, body

    def _copy(self, text: str, parent: tk.Misc) -> None:
        self.root.clipboard_clear()
        self.root.clipboard_append(text)
        self.root.update()  # so the clipboard keeps the text after the dialog closes
        messagebox.showinfo(TITLE, "Copied.", parent=parent)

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

    def _error(self, message: str, parent: tk.Misc | None = None) -> None:
        messagebox.showerror(TITLE, message, parent=parent or self.root)

    def _set_status(self, text: str, color: str) -> None:
        self.status_label.config(text=text, foreground=color)

    # -- daemon and tray -------------------------------------------------------------

    def _start_daemon(self) -> None:
        """Use a daemon already on the port (``yoraito-sync serve``), or start one here."""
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
                             on_add_company=lambda: self._on_main(self._add_company_from_tray),
                             on_quit=lambda: self._on_main(self._quit))
        self.tray.run_detached()

    def _add_company_from_tray(self) -> None:
        self._show()
        self._open_connect()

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
        self._companies = {company_label(c): c["tenant_id"] for c in companies}
        self._kinds = {c["tenant_id"]: c.get("kind", "company") for c in companies}
        self._connected = {c["tenant_id"] for c in companies if c.get("connected")}
        labels = list(self._companies)
        self.company_combo["values"] = labels
        keep = next((label for label, tenant in self._companies.items() if tenant == current),
                    labels[0] if labels else "")
        self.company_var.set(keep)
        connected = sum(1 for c in companies if c["connected"])
        self.conn_status.config(
            text=f"{connected} {'company' if connected == 1 else 'companies'} connected" if connected
            else "No company connected yet",
            foreground="green" if connected else MUTED)
        self._status = {c["tenant_id"]: c for c in status.get("companies", [])}
        self._set_status("Running", "green")
        self._company_changed()

    def _company_changed(self) -> None:
        self._show_sync_status()
        group = is_group(self._tenant())
        for button in self.sync_buttons:
            button.state(["disabled"] if group else ["!disabled"])
        self._refresh_details()

    def _show_sync_status(self) -> None:
        tenant = self._tenant()
        entry = self._status.get(tenant) if tenant else None
        if tenant is None:
            text = NO_COMPANY_HINT
        elif is_group(tenant):
            text = "A consolidation group is not synced: its figures come from consolidating its companies."
        elif entry is None:
            text = "Not connected, so it does not sync."
        elif entry.get("running"):
            text = "Syncing..."
        elif entry.get("last_sync"):
            last = entry["last_sync"]
            when = local_time(last.get("finished_at") or last.get("started_at"))
            text = f"Last sync {when}: " + ("done" if last.get("ok") else f"failed. {last.get('error', '')}".strip())
        else:
            text = "Not synced yet."
        self.sync_status.config(text=text, foreground=MUTED)

    def _refresh_details(self) -> None:
        """The chosen company's Google Sheet and Excel for the web state, under their boxes."""
        tenant = self._tenant()
        if tenant is None:
            self.sheets_status.config(text="", foreground=MUTED)
            self.web_status.config(text="", foreground=MUTED)
            return

        def work():
            found = {}
            for name, call in (("target", self.api.sheet_target), ("web", self.api.excel_online_status)):
                try:
                    found[name] = call(tenant)
                except DaemonError as exc:
                    found[name] = str(exc)
            return found

        self._background("Could not read the company's details", work,
                         lambda found: self._show_details(tenant, found), on_error=lambda _message: None)

    def _show_details(self, tenant: str, found: dict) -> None:
        if tenant != self._tenant():
            return
        target, web = found.get("target"), found.get("web")
        self.sheets_status.config(text=describe_target(target) if isinstance(target, dict) else target or "",
                                  foreground=MUTED)
        if tenant not in self._pushing:
            self.web_status.config(text=describe_push(web) if isinstance(web, dict) else web or "",
                                   foreground=MUTED)

    def _tenant(self) -> str | None:
        return self._companies.get(self.company_var.get())

    def _label(self, tenant: str) -> str:
        return next((label for label, t in self._companies.items() if t == tenant), tenant)

    def _need_tenant(self) -> str | None:
        tenant = self._tenant()
        if tenant is None:
            messagebox.showinfo(TITLE, "There is no company yet. Click Connect..., or load the demo company.",
                                parent=self.root)
        return tenant

    def _chosen_template(self) -> str | None:
        choice = self.template_var.get()
        return None if choice == ALL_TEMPLATES else self._templates[choice]

    # -- connecting ---------------------------------------------------------------------------

    def _connect_google(self) -> None:
        self._background("Could not start the Google login", self.api.connect_google, self._login_opened)

    def _connect_microsoft(self) -> None:
        self._background("Could not start the Microsoft login", self.api.connect_microsoft,
                         lambda url: self._login_opened(url, "Sign in with your work or school Microsoft account. "))

    def _login_opened(self, url: str, extra: str = "") -> None:
        webbrowser.open(url)
        messagebox.showinfo(TITLE, f"{extra}Finish the login in your browser, then come back here.", parent=self.root)

    def _open_connect(self) -> None:
        top, body = self._dialog("Add a company: connect its accounting system")
        system = tk.StringVar(value="quickbooks")
        choices = ttk.Frame(body)
        choices.grid(row=0, column=0, sticky="nw", padx=(0, 18))
        details = ttk.Frame(body, width=400)
        details.grid(row=0, column=1, sticky="nw")
        hint = ttk.Label(details, wraplength=380, justify=tk.LEFT)
        hint.pack(anchor=tk.W, pady=(0, 8))

        netsuite = ttk.Frame(details)
        account = tk.StringVar()
        ttk.Label(netsuite, text="Account ID").grid(row=0, column=0, sticky="w", padx=(0, 8))
        ttk.Entry(netsuite, textvariable=account, width=24).grid(row=0, column=1, sticky="w")
        ttk.Label(netsuite, text="Setup > Company > Company Information in NetSuite. It looks like 1234567, or "
                                 "1234567_SB1 for a sandbox.", foreground=MUTED, wraplength=380,
                  justify=tk.LEFT).grid(row=1, column=0, columnspan=2, sticky="w", pady=(4, 0))

        tally = ttk.Frame(details)
        host, port, company = tk.StringVar(value="localhost"), tk.StringVar(value="9000"), tk.StringVar()
        ttk.Label(tally, text="Computer").grid(row=0, column=0, sticky="w", padx=(0, 8))
        ttk.Entry(tally, textvariable=host, width=24).grid(row=0, column=1, sticky="w")
        ttk.Label(tally, text="Port").grid(row=1, column=0, sticky="w", padx=(0, 8), pady=(4, 0))
        ttk.Entry(tally, textvariable=port, width=8).grid(row=1, column=1, sticky="w", pady=(4, 0))
        ttk.Label(tally, text="localhost is this computer; for another PC, its name or address. The port is "
                              "9000 unless someone changed it in TallyPrime.", foreground=MUTED, wraplength=380,
                  justify=tk.LEFT).grid(row=2, column=0, columnspan=2, sticky="w", pady=(4, 6))
        listed = tk.Listbox(tally, height=5, width=48, exportselection=False)
        listed.grid(row=3, column=0, columnspan=2, sticky="we")
        names: list[str] = []
        ttk.Label(tally, text="Company").grid(row=4, column=0, sticky="w", padx=(0, 8), pady=(6, 0))
        ttk.Entry(tally, textvariable=company, width=36).grid(row=4, column=1, sticky="w", pady=(6, 0))
        ttk.Label(tally, text="As TallyPrime shows it. Choose it in the list, or type it.", foreground=MUTED
                  ).grid(row=5, column=1, sticky="w")

        def tally_port() -> int | None:
            try:
                value = int(port.get().strip())
            except ValueError:
                value = 0
            if not 1 <= value <= 65535:
                self._error("The port is a number from 1 to 65535, usually 9000.", parent=top)
                return None
            return value

        def list_companies():
            number = tally_port()
            if number is None:
                return

            def show(found):
                if not top.winfo_exists():
                    return
                names[:] = [c["name"] for c in found]
                listed.delete(0, tk.END)
                for c in found:
                    listed.insert(tk.END, c["name"] + ("  (connected already)" if c.get("connected") else ""))
                if not found:
                    listed.insert(tk.END, "No company is open in TallyPrime. Open one with Company > Select.")

            self._background("Could not list the TallyPrime companies",
                             lambda: self.api.tally_companies(host.get(), number), show,
                             on_error=lambda message: self._error(message, parent=top))

        def picked(_event=None):
            chosen = listed.curselection()
            if chosen and chosen[0] < len(names):
                company.set(names[chosen[0]])

        listed.bind("<<ListboxSelect>>", picked)
        ttk.Button(tally, text="List companies", command=list_companies).grid(row=0, column=1, sticky="e")

        def show_system():
            key = system.get()
            hint.config(text=CONNECT_HINTS[key])
            netsuite.pack_forget()
            tally.pack_forget()
            if key == "netsuite":
                netsuite.pack(anchor=tk.W, fill=tk.X)
            elif key == "tally":
                tally.pack(anchor=tk.W, fill=tk.X)

        for key in CONNECT_SYSTEMS:
            ttk.Radiobutton(choices, text=systems.name(key), value=key, variable=system,
                            command=show_system).pack(anchor=tk.W, pady=2)

        def failed(message):
            self._error(message, parent=top)

        def connect():
            key, name = system.get(), systems.name(system.get())
            if key == "tally":
                number = tally_port()
                if number is None:
                    return
                if not company.get().strip():
                    self._error("Enter the company's name as TallyPrime shows it, or choose it from List companies.",
                                parent=top)
                    return

                def connected(reply):
                    if top.winfo_exists():
                        top.destroy()
                    messagebox.showinfo(TITLE, f"Connected {reply['company_name']} as {reply['tenant_id']}."
                                        + (" The first sync has started." if reply.get("sync_started") else ""),
                                        parent=self.root)
                    self._refresh()

                self._background("Could not connect TallyPrime",
                                 lambda: self.api.connect_tally(company.get(), host.get(), number), connected,
                                 on_error=failed)
                return

            def opened(url):
                if top.winfo_exists():
                    top.destroy()
                self._login_opened(url)
                self.root.after(10_000, self._refresh)

            self._background(f"Could not start the {name} login", lambda: self.api.connect(key, account.get()),
                             opened, on_error=failed)

        buttons = ttk.Frame(body)
        buttons.grid(row=1, column=0, columnspan=2, sticky="e", pady=(16, 0))
        ttk.Button(buttons, text="Cancel", command=top.destroy).pack(side=tk.RIGHT)
        ttk.Button(buttons, text="Connect", command=connect).pack(side=tk.RIGHT, padx=(0, 5))
        show_system()

    # -- syncing -----------------------------------------------------------------------------------

    def _sync(self, mode: str) -> None:
        tenant = self._need_tenant()
        if tenant is None or is_group(tenant):
            return

        def started(_result):
            self.sync_status.config(text="Full sync running..." if mode == "full" else "Syncing...",
                                    foreground="blue")
            self.root.after(5000, self._refresh)

        self._background("Could not start the sync", lambda: self.api.sync(tenant, mode), started)

    def _show_sync_log(self) -> None:
        tenant = self._need_tenant()
        if tenant is None or is_group(tenant):
            return
        self._background("Could not read the sync log", lambda: self.api.sync_log(tenant, 10),
                         lambda entries: self._sync_log_window(tenant, entries))

    def _sync_log_window(self, tenant: str, entries: list[dict]) -> None:
        top, body = self._dialog(f"Sync log: {self._label(tenant)}", modal=False)
        ttk.Label(body, text="The last 10 syncs of this company, newest first, with their notes and errors.",
                  foreground=MUTED).pack(anchor=tk.W, pady=(0, 6))
        frame = ttk.Frame(body)
        frame.pack(fill=tk.BOTH, expand=True)
        text = tk.Text(frame, width=90, height=22, wrap=tk.WORD)
        scroll = ttk.Scrollbar(frame, orient=tk.VERTICAL, command=text.yview)
        text.configure(yscrollcommand=scroll.set)
        text.pack(side=tk.LEFT, fill=tk.BOTH, expand=True)
        scroll.pack(side=tk.RIGHT, fill=tk.Y)
        text.insert("1.0", "\n\n".join(describe_sync(e) for e in entries) or "No sync has run for this company yet.")
        text.config(state=tk.DISABLED)
        ttk.Label(body, text=f"Every sync of every company is in {app_dir(APP) / 'sync_log.jsonl'}.",
                  foreground=MUTED, wraplength=640, justify=tk.LEFT).pack(anchor=tk.W, pady=(6, 0))
        ttk.Button(body, text="Close", command=top.destroy).pack(anchor=tk.E, pady=(10, 0))

    def _remove_company(self) -> None:
        tenant = self._need_tenant()
        if tenant is None:
            return
        label = self._label(tenant)
        if is_group(tenant):
            messagebox.showinfo(TITLE, f"{label} is a consolidation group. Its companies stay as they are; a group "
                                "is changed through the command line or an AI assistant.", parent=self.root)
            return
        if tenant in getattr(self, "_connected", set()):
            if not messagebox.askyesno(
                    TITLE, f"Remove {label}?\n\nYoraito Sync stops syncing it and forgets its login, unless another "
                    "company uses the same login.", parent=self.root):
                return
            delete = messagebox.askyesnocancel(
                TITLE, f"Also delete {label}'s stored books from this computer?\n\nYes deletes them: workbooks "
                "and AI assistants can no longer read this company. No keeps them, without syncing.",
                parent=self.root)
            if delete is None:
                return
        else:
            if not messagebox.askyesno(
                    TITLE, f"Delete {label}'s stored books from this computer?\n\nIt isn't connected, so this "
                    "only deletes its data. Workbooks and AI assistants can no longer read it.", parent=self.root):
                return
            delete = True

        def done(result: dict) -> None:
            login = {"revoked": "Its login was revoked.", "forgotten": "Its login was deleted from this computer.",
                     "shared": "Its login stays, because another company uses it."}.get(result.get("login"), "")
            data = "Its stored books were deleted." if result.get("data_deleted") else (
                "Its stored books stay on this computer." if result.get("disconnected") else "")
            messagebox.showinfo(TITLE, " ".join(p for p in (f"{label} was removed.", login, data) if p),
                                parent=self.root)
            self._refresh()

        self._background("Could not remove the company", lambda: self.api.remove_company(tenant, delete), done)

    def _load_demo(self) -> None:
        def work():
            from ..demo import load_demo

            return load_demo(SnapshotStore(storage_root()))

        self._background("Could not load the demo company", work, lambda _result: self._refresh())

    # -- Excel ---------------------------------------------------------------------------------------

    def _generate_excel(self) -> None:
        tenant = self._need_tenant()
        if tenant is None:
            return
        template_id = self._chosen_template()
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

    @staticmethod
    def _skipped_note(skipped: list[dict] | None) -> str:
        note = "".join(f"  {t['title']}: {t['reason']}\n" for t in skipped or [])
        return f"Left out, because the company has no data for them:\n{note}\n" if note else ""

    def _workbook_built(self, result: dict, skipped: list[dict] | None = None) -> None:
        self.last_workbook = Path(result["out"])
        self.excel_status.config(text=f"Saved {self.last_workbook}" + (f". Skipped {len(skipped)} without data."
                                                                        if skipped else ""))
        if messagebox.askyesno(TITLE, f"Saved {self.last_workbook.name}.\n\n{self._skipped_note(skipped)}"
                               "Open it in Excel now?", parent=self.root):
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

    # -- Excel for the web --------------------------------------------------------------------------

    def _push_excel_online(self) -> None:
        tenant = self._need_tenant()
        if tenant is None:
            return
        template_id = self._chosen_template()

        def work():
            ids, skipped = self.api.plan_workbook(tenant, template_id)
            self.api.excel_online_push(tenant, ids)
            return skipped

        def started(skipped):
            self._pushing.add(tenant)
            if tenant == self._tenant():
                self.web_status.config(text="Pushing to Excel for the web...", foreground="blue")
            self._poll_push(tenant, skipped, time.monotonic() + PUSH_TIMEOUT_S)

        self._background("Could not push to Excel for the web", work, started)

    def _poll_push(self, tenant: str, skipped: list[dict], deadline: float) -> None:
        def check(status):
            if status.get("running") and time.monotonic() < deadline:
                self.root.after(POLL_MS, lambda: self._poll_push(tenant, skipped, deadline))
                return
            self._pushing.discard(tenant)
            self._push_finished(tenant, status, skipped)

        def lost(message):
            self._pushing.discard(tenant)
            self._error(message)

        self._background("Could not read how the push to Excel for the web went",
                         lambda: self.api.excel_online_status(tenant), check, on_error=lost)

    def _push_finished(self, tenant: str, status: dict, skipped: list[dict]) -> None:
        if tenant == self._tenant():
            self.web_status.config(text=describe_push(status), foreground=MUTED)
        if status.get("running"):
            self._error("The push to Excel for the web is still running after an hour. Its result will show "
                        "here when it ends.")
            return
        last = status.get("last_push") or {}
        if not last.get("ok"):
            self._error(f"The push to Excel for the web failed: {last.get('error') or 'no reason was recorded'}")
            return
        sheets = "".join(f"  {s['sheet']}: {s['rows']} rows\n" for s in last.get("sheets") or [])
        text = f"Wrote {last.get('name') or 'the workbook'} in your OneDrive:\n{sheets}\n{self._skipped_note(skipped)}"
        if not last.get("url"):
            messagebox.showinfo(TITLE, text.rstrip(), parent=self.root)
        elif messagebox.askyesno(TITLE, f"{text}Open it in Excel for the web?", parent=self.root):
            webbrowser.open(last["url"])

    # -- Google Sheets ----------------------------------------------------------------------------

    def _push_sheets(self) -> None:
        tenant = self._need_tenant()
        if tenant is None:
            return
        target = simpledialog.askstring(
            "Push to Google Sheets",
            "Leave this empty to write into the spreadsheet chosen with\n"
            "Choose spreadsheet... (or a new one if none was chosen),\n"
            "or paste the link of one Yoraito Sync created before to update it.",
            parent=self.root)
        if target is None:
            return
        self._background("Could not push to Google Sheets", lambda: self.api.push_sheets(tenant, target),
                         self._pushed)

    def _pushed(self, result: dict) -> None:
        if messagebox.askyesno(TITLE, f"Wrote {result['rows']} rows. Open the spreadsheet?", parent=self.root):
            webbrowser.open(result["url"])

    def _choose_spreadsheet(self) -> None:
        tenant = self._need_tenant()
        if tenant is None:
            return

        def work():
            before = self.api.sheet_target(tenant).get("spreadsheet_id")
            return before, self.api.picker_url(tenant)

        def opened(result):
            before, url = result
            webbrowser.open(url)
            if tenant == self._tenant():
                self.sheets_status.config(text="Choose the spreadsheet in your browser. It shows here once chosen.",
                                          foreground="blue")
            self._watch_target(tenant, before, time.monotonic() + PICKER_WAIT_S)

        self._background("Could not open Google's file picker", work, opened)

    def _watch_target(self, tenant: str, before: str | None, deadline: float) -> None:
        """Follow the company's chosen spreadsheet until the picker page saves a new one, or for 5 minutes."""
        def check(target):
            chosen = target.get("spreadsheet_id")
            if (not chosen or chosen == before) and time.monotonic() < deadline:
                self.root.after(3000, lambda: self._watch_target(tenant, before, deadline))
            elif tenant == self._tenant():
                self.sheets_status.config(text=describe_target(target), foreground=MUTED)

        self._background("Could not read the chosen spreadsheet", lambda: self.api.sheet_target(tenant), check,
                         on_error=lambda _message: None)

    # -- the install key and the AI assistant --------------------------------------------------

    def _open_key(self) -> None:
        try:
            key = self.api.install_key()
        except DaemonError as exc:
            self._error(str(exc))
            return
        top, body = self._dialog("Install key", modal=False)
        ttk.Label(body, wraplength=460, justify=tk.LEFT, text=(
            "Excel workbooks, the command line and AI assistants send this key with every request to Yoraito "
            "Sync. Each workbook keeps a copy in its YoraitoKey query. If a refresh says the credentials are "
            "invalid, paste this key there.")).pack(anchor=tk.W)
        value = tk.StringVar(value=key)
        row = ttk.Frame(body)
        row.pack(fill=tk.X, pady=10)
        ttk.Entry(row, textvariable=value, state="readonly", width=52).pack(side=tk.LEFT, fill=tk.X, expand=True)
        ttk.Button(row, text="Copy", command=lambda: self._copy(value.get(), top)).pack(side=tk.RIGHT, padx=(5, 0))
        ttk.Label(body, wraplength=460, justify=tk.LEFT, foreground=MUTED, text=(
            "Replace key makes a new key at once, so a copy of a workbook that went to someone else stops "
            "working.")).pack(anchor=tk.W)

        def replace():
            if not messagebox.askyesno(TITLE, (
                    "Replace the install key?\n\n"
                    "Every workbook built with the current key stops refreshing, with \"yoraito-sync answered 401: "
                    "install_key_required\", until you build it again or paste the new key into its YoraitoKey "
                    "query. Browser pages need Open dashboard again, and an AI client set up on this computer "
                    "needs restarting."), icon="warning", parent=top):
                return
            try:
                value.set(self.api.rotate_key())
            except DaemonError as exc:
                self._error(str(exc), parent=top)
                return
            messagebox.showinfo(TITLE, "The new key is in use. Build your workbooks again, or paste this key into "
                                       "their YoraitoKey query.", parent=top)

        buttons = ttk.Frame(body)
        buttons.pack(fill=tk.X, pady=(12, 0))
        ttk.Button(buttons, text="Close", command=top.destroy).pack(side=tk.RIGHT)
        ttk.Button(buttons, text="Replace key...", command=replace).pack(side=tk.LEFT)

    def _open_ai(self) -> None:
        from ..cli import mcp_config

        snippet = json.dumps(mcp_config(), indent=2)
        top, body = self._dialog("Set up an AI assistant", modal=False)
        steps = (
            "An AI assistant such as Claude Desktop or Cursor can read your synced books through Yoraito Sync, "
            "start a sync, trace a figure and export a workbook. It never writes to your accounting systems.\n\n"
            "1. Copy the entry below.\n"
            "2. Add it to your AI client's MCP settings. Claude Desktop: Settings > Developer > Edit Config, "
            "then claude_desktop_config.json. Cursor: .cursor/mcp.json. If the file has an \"mcpServers\" "
            "section already, add the \"yoraito-sync\" part to it.\n"
            "3. Restart the AI client. It starts Yoraito Sync's assistant tools by itself; keep Yoraito Sync "
            "running, because they read through it.")
        ttk.Label(body, text=steps, wraplength=640, justify=tk.LEFT).pack(anchor=tk.W)
        text = tk.Text(body, width=80, height=snippet.count("\n") + 3, wrap=tk.CHAR)
        text.insert("1.0", snippet)
        text.config(state=tk.DISABLED)
        text.pack(fill=tk.X, pady=10)
        ttk.Label(body, wraplength=640, justify=tk.LEFT, foreground=MUTED, text=(
            "Tool results, such as figures, account names and ledger lines, go to the AI service behind your "
            "client. Use one your firm has approved for client data. Every tool call is logged in "
            f"{app_dir(APP) / 'mcp_tool_calls.jsonl'}.")).pack(anchor=tk.W)
        buttons = ttk.Frame(body)
        buttons.pack(fill=tk.X, pady=(12, 0))
        ttk.Button(buttons, text="Close", command=top.destroy).pack(side=tk.RIGHT)
        ttk.Button(buttons, text="Copy", command=lambda: self._copy(snippet, top)).pack(side=tk.RIGHT, padx=(0, 5))

    # -- Settings (administrator) ----------------------------------------------------------------

    def _open_settings(self) -> None:
        self._show()

        def failed(message):
            if messagebox.askyesno(TITLE, f"{message}\n\nOpen the folder with settings.json?", parent=self.root):
                self._open(app_dir(APP))

        self._background("Could not open Settings", lambda: (Settings.load(), self.api.app_keys()),
                         lambda found: self._settings_dialog(*found), on_error=failed)

    def _settings_dialog(self, current: Settings, keys: dict[str, dict]) -> None:
        top, body = self._dialog("Settings")
        port = self.settings.port
        ttk.Label(body, wraplength=600, justify=tk.LEFT, foreground=MUTED, text=(
            "For whoever sets up Yoraito Sync. Client secrets go to Windows Credential Manager and are never "
            "shown here: \"saved\" means one is there. Leave a secret empty to keep the saved one.")
                  ).pack(anchor=tk.W, pady=(0, 8))
        tabs = ttk.Notebook(body)
        tabs.pack(fill=tk.BOTH, expand=True)
        fields: dict[str, tk.StringVar] = {}
        apps: dict[str, tuple[tk.StringVar, tk.StringVar]] = {}

        def tab(title: str) -> ttk.Frame:
            frame = ttk.Frame(tabs, padding=12)
            frame.columnconfigure(1, weight=1)
            tabs.add(frame, text=title)
            frame.next_row = 0
            return frame

        def row(frame, label, var, hint="", show="", status=None):
            r = frame.next_row
            ttk.Label(frame, text=label).grid(row=r, column=0, sticky="w", padx=(0, 10), pady=3)
            ttk.Entry(frame, textvariable=var, show=show, width=50).grid(row=r, column=1, sticky="we", pady=3)
            if status is not None:
                ttk.Label(frame, text=status, foreground=MUTED).grid(row=r, column=2, sticky="w", padx=(8, 0))
            frame.next_row += 1
            if hint:
                ttk.Label(frame, text=hint, foreground=MUTED, wraplength=480, justify=tk.LEFT).grid(
                    row=frame.next_row, column=1, columnspan=2, sticky="w", pady=(0, 6))
                frame.next_row += 1

        def setting(frame, name, label, hint="", show="", value=None, status=None):
            fields[name] = tk.StringVar(value=getattr(current, name) if value is None else value)
            row(frame, label, fields[name], hint, show, status)

        def heading(frame, text):
            ttk.Label(frame, text=text, font=("Helvetica", 10, "bold")).grid(
                row=frame.next_row, column=0, columnspan=3, sticky="w", pady=(8, 2))
            frame.next_row += 1

        def app(frame, system, hint=""):
            saved = keys.get(system) or {}
            apps[system] = (tk.StringVar(value=saved.get("client_id", "")), tk.StringVar())
            row(frame, "Client ID", apps[system][0])
            row(frame, "Client secret", apps[system][1], hint, show="•",
                status="saved" if saved.get("secret_saved") else "not saved")

        def choice(frame, label, options, value, hint=""):
            var = tk.StringVar(value=next((text for v, text in options if v == value), options[0][1]))
            r = frame.next_row
            ttk.Label(frame, text=label).grid(row=r, column=0, sticky="w", padx=(0, 10), pady=3)
            ttk.Combobox(frame, textvariable=var, state="readonly", width=40,
                         values=[text for _, text in options]).grid(row=r, column=1, sticky="w", pady=3)
            frame.next_row += 1
            if hint:
                ttk.Label(frame, text=hint, foreground=MUTED, wraplength=480, justify=tk.LEFT).grid(
                    row=frame.next_row, column=1, columnspan=2, sticky="w", pady=(0, 6))
                frame.next_row += 1
            return lambda: next(v for v, text in options if text == var.get())

        qbo = tab("QuickBooks")
        qbo_mode = choice(qbo, "Login method", QBO_MODES, current.qbo_mode)
        qbo_env = choice(qbo, "Company type", QBO_ENVIRONMENTS, current.qbo_environment)
        heading(qbo, "Hosted login: the two values Yoraito gives you")
        setting(qbo, "qbo_hosted_exchange_url", "Exchange URL")
        setting(qbo, "qbo_hosted_client_id", "Client ID")
        heading(qbo, "Your firm's own Intuit app (developer.intuit.com)")
        app(qbo, "quickbooks")
        setting(qbo, "qbo_byo_redirect_uri", "Redirect URI", hint=(
            f"As registered in the app: http://localhost:{port}/oauth/qbo/callback for a sandbox company, or an "
            "https relay page for production."))

        xero = tab("Xero")
        setting(xero, "xero_client_id", "Client ID", hint=(
            "An app of type Auth code with PKCE at developer.xero.com (it has no secret), with the redirect URI "
            f"http://localhost:{port}/oauth/xero/callback."))

        zoho = tab("Zoho Books")
        app(zoho, "zoho", hint=(
            "A Server-based application in Zoho's API console (api-console.zoho.com), with the redirect URI "
            f"http://localhost:{port}/oauth/zoho/callback and Multi DC turned on."))

        netsuite = tab("NetSuite")
        app(netsuite, "netsuite")
        public = tk.BooleanVar(value=bool((keys.get("netsuite") or {}).get("saved"))
                               and not (keys.get("netsuite") or {}).get("secret_saved"))
        ttk.Checkbutton(netsuite, text="Public client (the integration record has no client secret)",
                        variable=public).grid(row=netsuite.next_row, column=1, columnspan=2, sticky="w", pady=(0, 6))
        netsuite.next_row += 1
        default_relay = Settings().netsuite_redirect_uri
        setting(netsuite, "netsuite_redirect_uri", "Relay page address", hint=(
            "The https address registered as the integration record's redirect URI. "
            + (f"Leave it empty for Yoraito's hosted relay, {default_relay}." if default_relay
               else "Host relay/netsuite.html from the yoraito-sync source on any https address.")))

        sage = tab("Sage")
        app(sage, "sage", hint=(
            "An app in Sage Developer Self Service (developerselfservice.sageone.com), with the callback URL "
            f"http://localhost:{port}/oauth/sage/callback."))

        google = tab("Google")
        setting(google, "google_client_id", "Client ID", hint="An OAuth client of type Desktop app, with the Google "
                                                              "Sheets API turned on.")
        setting(google, "google_client_secret", "Client secret", show="•", value="",
                status="saved" if current.google_client_secret else "not saved", hint=(
                    "Kept in settings.json, not in Credential Manager: Google does not treat a desktop app's "
                    "client secret as confidential."))
        setting(google, "google_api_key", "API key", hint=(
            "To choose an existing spreadsheet: an API key restricted to the Google Picker API."))
        setting(google, "google_app_id", "App ID", hint="The project number of the same Google Cloud project.")

        microsoft = tab("Microsoft")
        setting(microsoft, "ms_client_id", "Client ID", hint=(
            "For Excel for the web: an app registration in Microsoft Entra, with the redirect URI "
            "http://localhost/oauth/microsoft/callback under Mobile and desktop applications."))
        setting(microsoft, "ms_tenant", "Tenant", hint=(
            "common, organizations, or your organisation's tenant ID or domain (needed for a single-tenant app)."))

        sync = tab("Sync and TallyPrime")
        setting(sync, "sync_interval_minutes", "Check every (minutes)", value=str(current.sync_interval_minutes),
                hint=("How often Yoraito Sync checks which companies are due, and the interval for QuickBooks "
                      "companies. 0 turns the schedule off; Sync now still works. Xero, Zoho Books, TallyPrime, "
                      "NetSuite and Sage keep their own intervals (settings.json), and never sync more often "
                      "than these checks."))
        setting(sync, "tally_allowed_hosts", "TallyPrime allowed hosts", value=", ".join(current.tally_allowed_hosts),
                hint=("Only for a TallyPrime outside this computer and the office network, for example over a VPN "
                      "on a public address: its name or address, several separated by commas. Yoraito Sync "
                      "refuses to send TallyPrime requests anywhere else."))

        def save():
            values = {name: var.get() for name, var in fields.items()}
            values.update(qbo_mode=qbo_mode(), qbo_environment=qbo_env())
            entered = {system: (client_id.get(), secret.get()) for system, (client_id, secret) in apps.items()}
            is_public = public.get()

            def work():
                changes = check_settings(values)  # everything is checked before anything is saved
                records = {system: check_app_keys(system, *entered[system], saved=self.api.saved_app(system),
                                                  public=is_public and system == "netsuite") for system in entered}
                for system, record in records.items():
                    if record is not None:
                        self.api.save_app_keys(system, record)
                return self.api.save_settings(changes)

            def saved(result):
                if top.winfo_exists():
                    top.destroy()
                if result.get("reload_error"):
                    text = (f"Saved. The running Yoraito Sync could not read them again ({result['reload_error']}), "
                            "so quit it from the tray and start it again.")
                elif result.get("restart_needed"):
                    text = "Saved. settings.json names another port: quit Yoraito Sync from the tray and start it again."
                else:
                    text = "Saved. Yoraito Sync uses the new settings now."
                messagebox.showinfo(TITLE, text, parent=self.root)
                self._refresh()

            self._background("Could not save the settings", work, saved,
                             on_error=lambda message: self._error(message, parent=top))

        buttons = ttk.Frame(body)
        buttons.pack(fill=tk.X, pady=(12, 0))
        ttk.Button(buttons, text="Open settings folder", command=lambda: self._open(app_dir(APP))).pack(side=tk.LEFT)
        ttk.Label(buttons, text="Port and per-system intervals: settings.json.", foreground=MUTED).pack(
            side=tk.LEFT, padx=(8, 0))
        ttk.Button(buttons, text="Cancel", command=top.destroy).pack(side=tk.RIGHT)
        ttk.Button(buttons, text="Save", command=save).pack(side=tk.RIGHT, padx=(0, 5))


def main(secrets: SecretStore | None = None) -> None:
    from ..settings import apply_packaged_defaults

    apply_packaged_defaults()
    # A windowed .exe has no stdout or stderr, and uvicorn's log setup calls sys.stdout.isatty().
    for name in ("stdout", "stderr"):
        if getattr(sys, name) is None:
            setattr(sys, name, open(os.devnull, "w", encoding="utf-8"))
    instance = SingleInstance.for_data_folder()
    if not instance.acquire():
        if instance.show_first():
            return  # the window that is open already comes forward
        root = tk.Tk()
        root.withdraw()
        messagebox.showinfo(TITLE, "Yoraito Sync is already running. Click its icon in the notification area by "
                                   "the clock.", parent=root)
        root.destroy()
        return
    settings, problem = load_settings()
    root = tk.Tk()
    if settings is None:
        root.withdraw()
        messagebox.showerror(TITLE, f"Yoraito Sync cannot start: {problem}", parent=root)
        root.destroy()
        instance.close()
        return
    YoraitoSyncGUI(root, secrets or default_secrets(), settings, instance)
    root.mainloop()
    instance.close()


if __name__ == "__main__":
    main()
