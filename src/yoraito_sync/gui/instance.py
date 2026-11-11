"""One Yoraito Sync window per Windows session and data folder.

Starting the app a second time used to open a second window and a second tray icon. Now
the first start holds a named mutex; a second start finds it held, sets a named event that
the first start waits on, and quits, and the first start brings its window forward. The
names carry a hash of the data folder, so a copy run against another ``YORAITO_HOME`` (a
test, a screenshot) is not stopped by the installed one.

Windows only, through kernel32 and user32 with ctypes; elsewhere every start is the first.
"""

from __future__ import annotations

import hashlib
import sys
import threading
from collections.abc import Callable

ERROR_ALREADY_EXISTS = 183
EVENT_MODIFY_STATE = 0x0002
WAIT_OBJECT_0 = 0
ASFW_ANY = -1


def instance_name(data_folder: str) -> str:
    """``Local\\YoraitoSync-<hash>``: per Windows session, per data folder (case-insensitive, as Windows paths)."""
    digest = hashlib.sha256(data_folder.lower().encode("utf-8")).hexdigest()[:16]
    return f"Local\\YoraitoSync-{digest}"


class SingleInstance:
    def __init__(self, name: str) -> None:
        self.name = name
        self._mutex = None
        self._event = None
        self._thread: threading.Thread | None = None
        self._stop = threading.Event()
        if sys.platform == "win32":
            import ctypes
            from ctypes import wintypes

            self._k32 = ctypes.WinDLL("kernel32", use_last_error=True)
            self._k32.CreateMutexW.restype = wintypes.HANDLE
            self._k32.CreateMutexW.argtypes = [wintypes.LPVOID, wintypes.BOOL, wintypes.LPCWSTR]
            self._k32.CreateEventW.restype = wintypes.HANDLE
            self._k32.CreateEventW.argtypes = [wintypes.LPVOID, wintypes.BOOL, wintypes.BOOL, wintypes.LPCWSTR]
            self._k32.OpenEventW.restype = wintypes.HANDLE
            self._k32.OpenEventW.argtypes = [wintypes.DWORD, wintypes.BOOL, wintypes.LPCWSTR]
            self._k32.SetEvent.argtypes = [wintypes.HANDLE]
            self._k32.WaitForSingleObject.restype = wintypes.DWORD
            self._k32.WaitForSingleObject.argtypes = [wintypes.HANDLE, wintypes.DWORD]
            self._k32.CloseHandle.argtypes = [wintypes.HANDLE]
            self._get_last_error = ctypes.get_last_error
            self._user32 = ctypes.WinDLL("user32", use_last_error=True)

    @classmethod
    def for_data_folder(cls) -> SingleInstance:
        from yoraito_core.paths import yoraito_home

        return cls(instance_name(str(yoraito_home().resolve())))

    def acquire(self) -> bool:
        """True when this is the first start; it then holds the mutex until it ends (or :meth:`close`)."""
        if sys.platform != "win32":
            return True
        handle = self._k32.CreateMutexW(None, False, self.name)
        if not handle:
            return True  # no mutex: rather two windows than none
        if self._get_last_error() == ERROR_ALREADY_EXISTS:
            self._k32.CloseHandle(handle)
            return False
        self._mutex = handle
        self._event = self._k32.CreateEventW(None, False, False, self.name + "-show")
        return True

    def listen(self, on_show: Callable[[], None]) -> None:
        """Call ``on_show`` (on a background thread) whenever a second start asks for the window."""
        if not self._event:
            return

        def wait():
            while not self._stop.is_set():
                if self._k32.WaitForSingleObject(self._event, 500) == WAIT_OBJECT_0 and not self._stop.is_set():
                    on_show()

        self._thread = threading.Thread(target=wait, name="single-instance", daemon=True)
        self._thread.start()

    def show_first(self) -> bool:
        """From a second start: ask the first to show its window. False when it cannot be reached."""
        if sys.platform != "win32":
            return False
        event = self._k32.OpenEventW(EVENT_MODIFY_STATE, False, self.name + "-show")
        if not event:
            return False
        try:
            # This start is the one the user just made, so it may hand the foreground to the first one.
            self._user32.AllowSetForegroundWindow(ASFW_ANY)
            return bool(self._k32.SetEvent(event))
        finally:
            self._k32.CloseHandle(event)

    def close(self) -> None:
        self._stop.set()
        if self._thread is not None:
            self._thread.join(timeout=2)  # not while it waits on the event: closing a waited handle is undefined
        for handle in (self._event, self._mutex):
            if handle:
                self._k32.CloseHandle(handle)
        self._event = self._mutex = None
