"""yoraito-sync GUI window.

A minimal Tkinter application that wraps the daemon and exposes key actions
for non-technical users. No terminal required.

Usage:
    python -m yoraito_sync.gui.app
    # or
    yoraito-sync gui
"""

from __future__ import annotations

import json
import os
import subprocess
import sys
import threading
import webbrowser
from pathlib import Path

try:
    import tkinter as tk
    from tkinter import ttk, messagebox, filedialog
except ImportError:
    print("Tkinter is not available. Please install python3-tk.")
    sys.exit(1)

import httpx

from yoraito_sync import APP
from yoraito_sync.settings import Settings
from yoraito_core import installkey
from yoraito_core.secretstore import SecretStore
from yoraito_core.storage import SnapshotStore
from yoraito_core.paths import app_dir

PORT = 8765
BASE_URL = f"http://127.0.0.1:{PORT}"


class YoraitoSyncGUI:
    """Main application window."""

    def __init__(self, root: tk.Tk):
        self.root = root
        self.root.title("Yoraito Sync")
        self.root.geometry("600x400")
        self.root.resizable(False, False)

        self.settings = Settings.load()
        self.store = SecretStore() if not os.environ.get("YORAITO_NO_KEYCHAIN") else None
        self.key = None
        self.daemon_process = None

        self._build_ui()
        self._start_daemon()
        self._start_tray()

    def _build_ui(self):
        # Header
        header = ttk.Frame(self.root, padding=10)
        header.pack(fill=tk.X)
        ttk.Label(header, text="Yoraito Sync", font=("Helvetica", 18, "bold")).pack(side=tk.LEFT)
        self.status_label = ttk.Label(header, text="Starting...", foreground="gray")
        self.status_label.pack(side=tk.RIGHT)

        # Separator
        ttk.Separator(self.root, orient=tk.HORIZONTAL).pack(fill=tk.X)

        # Main content
        content = ttk.Frame(self.root, padding=20)
        content.pack(fill=tk.BOTH, expand=True)

        # Connection status
        conn_frame = ttk.LabelFrame(content, text="QuickBooks Connection", padding=10)
        conn_frame.pack(fill=tk.X, pady=(0, 10))

        self.conn_status = ttk.Label(conn_frame, text="Not connected", foreground="red")
        self.conn_status.pack(side=tk.LEFT)

        ttk.Button(conn_frame, text="Connect to QuickBooks", command=self._connect_qbo).pack(side=tk.RIGHT)

        # Sync status
        sync_frame = ttk.LabelFrame(content, text="Sync Status", padding=10)
        sync_frame.pack(fill=tk.X, pady=(0, 10))

        self.sync_status = ttk.Label(sync_frame, text="Last sync: never", foreground="gray")
        self.sync_status.pack(side=tk.LEFT)

        ttk.Button(sync_frame, text="Sync Now", command=self._sync_now).pack(side=tk.RIGHT)

        # Reports
        reports_frame = ttk.LabelFrame(content, text="Reports", padding=10)
        reports_frame.pack(fill=tk.X, pady=(0, 10))

        btn_frame = ttk.Frame(reports_frame)
        btn_frame.pack(fill=tk.X)

        ttk.Button(btn_frame, text="Generate Excel Workbook", command=self._generate_excel).pack(side=tk.LEFT, padx=(0, 5))
        ttk.Button(btn_frame, text="Open in Excel", command=self._open_excel).pack(side=tk.LEFT, padx=(0, 5))
        ttk.Button(btn_frame, text="Push to Google Sheets", command=self._push_sheets).pack(side=tk.LEFT)

        # Templates
        tmpl_frame = ttk.LabelFrame(content, text="Templates", padding=10)
        tmpl_frame.pack(fill=tk.X, pady=(0, 10))

        self.template_var = tk.StringVar(value="All templates")
        self.template_combo = ttk.Combobox(tmpl_frame, textvariable=self.template_var, state="readonly")
        self.template_combo.pack(side=tk.LEFT, fill=tk.X, expand=True, padx=(0, 5))
        ttk.Button(tmpl_frame, text="Load Templates", command=self._load_templates).pack(side=tk.RIGHT)

        # Footer
        footer = ttk.Frame(self.root, padding=10)
        footer.pack(fill=tk.X, side=tk.BOTTOM)
        ttk.Label(footer, text="yoraito-sync v0.1.0 — Free & Open Source", foreground="gray", font=("Helvetica", 9)).pack(side=tk.LEFT)
        ttk.Button(footer, text="Settings", command=self._open_settings).pack(side=tk.RIGHT)

    def _start_daemon(self):
        """Start the daemon in a background thread."""
        def run():
            try:
                import uvicorn
                from yoraito_sync.daemon import Services, create_app
                from yoraito_core.storage import SnapshotStore

                services = Services(
                    settings=self.settings,
                    secrets=self.store or SecretStore(),
                    store=SnapshotStore(app_dir(APP) / "storage"),
                    http=__import__("httpx").Client(timeout=130.0)
                )
                services.install_key()
                services.runner.start_schedule()
                self.key = services.install_key()
                self.root.after(0, lambda: self.status_label.config(text="Running", foreground="green"))
                uvicorn.run(create_app(services), host="127.0.0.1", port=self.settings.port, access_log=False)
            except Exception as e:
                self.root.after(0, lambda: self.status_label.config(text=f"Error: {e}", foreground="red"))

        threading.Thread(target=run, daemon=True).start()

    def _start_tray(self):
        """Start the system tray icon in a separate thread."""
        try:
            from .tray import TrayIcon, HAS_TRAY
            if HAS_TRAY:
                self.tray = TrayIcon(
                    daemon_url=BASE_URL,
                    on_sync_now=self._sync_now,
                    on_open_excel=self._open_excel,
                    on_open_settings=self._open_settings,
                    on_quit=lambda: self.root.destroy()
                )
                self.tray.run_detached()
        except Exception:
            pass  # Tray is optional

    def _connect_qbo(self):
        """Open browser to connect QuickBooks."""
        try:
            import webbrowser
            import httpx
            resp = httpx.post(f"{BASE_URL}/api/v1/qbo/connect", json={"mode": "hosted", "environment": "sandbox"}, timeout=10)
            url = resp.json()["authorize_url"]
            webbrowser.open(url)
            messagebox.showinfo("Connect to QuickBooks", "Complete the login in your browser. The app will connect automatically.")
        except Exception as e:
            messagebox.showerror("Error", f"Could not connect: {e}")

    def _sync_now(self):
        """Trigger a manual sync."""
        try:
            import httpx
            resp = httpx.post(f"{BASE_URL}/api/v1/connections/demo/sync", json={"mode": "full"}, timeout=10)
            if resp.status_code == 202:
                self.sync_status.config(text="Sync started...", foreground="blue")
            else:
                messagebox.showerror("Error", f"Sync failed: {resp.text}")
        except Exception as e:
            messagebox.showerror("Error", f"Could not sync: {e}")

    def _generate_excel(self):
        """Generate Excel workbook with selected templates."""
        try:
            import subprocess
            out_path = filedialog.asksaveasfilename(defaultextension=".xlsx", filetypes=[("Excel", "*.xlsx")])
            if not out_path:
                return
            subprocess.run(["yoraito-sync", "excel", "template", "--tenant", "demo", "--out", out_path], check=True)
            messagebox.showinfo("Success", f"Workbook saved to {out_path}")
        except Exception as e:
            messagebox.showerror("Error", f"Could not generate workbook: {e}")

    def _open_excel(self):
        """Open the most recent workbook in Excel."""
        try:
            import subprocess
            # Find the most recent .xlsx file
            files = sorted(Path.home().glob("*.xlsx"), key=lambda f: f.stat().st_mtime, reverse=True)
            if files:
                subprocess.run(["open", str(files[0])], check=True) if sys.platform == "darwin" else subprocess.run(["start", str(files[0])], shell=True)
            else:
                messagebox.showinfo("Info", "No Excel files found. Generate a workbook first.")
        except Exception as e:
            messagebox.showerror("Error", f"Could not open Excel: {e}")

    def _push_sheets(self):
        """Push data to Google Sheets."""
        try:
            import httpx
            sheet_id = filedialog.askstring("Google Sheets", "Enter spreadsheet ID:")
            if not sheet_id:
                return
            resp = httpx.post(f"{BASE_URL}/api/v1/tenants/demo/sheets/push", json={"spreadsheet_id": sheet_id}, timeout=30)
            messagebox.showinfo("Success", "Data pushed to Google Sheets!")
        except Exception as e:
            messagebox.showerror("Error", f"Could not push to Sheets: {e}")

    def _load_templates(self):
        """Load available templates from daemon."""
        try:
            import httpx
            resp = httpx.get(f"{BASE_URL}/api/v1/excel/templates", timeout=10)
            templates = resp.json()["templates"]
            self.template_combo["values"] = [t["title"] for t in templates]
            self.template_combo.current(0)
            messagebox.showinfo("Templates", f"Loaded {len(templates)} templates")
        except Exception as e:
            messagebox.showerror("Error", f"Could not load templates: {e}")

    def _open_settings(self):
        """Open settings dialog."""
        messagebox.showinfo("Settings", "Settings: Edit ~/.yoraito/sync/settings.json\n\nOr set environment variables:\nYORAITO_SYNC_PORT\nYORAITO_SYNC_SYNC_INTERVAL_MINUTES")


def main():
    root = tk.Tk()
    app = YoraitoSyncGUI(root)
    root.mainloop()


if __name__ == "__main__":
    main()
