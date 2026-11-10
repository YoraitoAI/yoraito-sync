"""yoraito-sync GUI: a window and a tray icon for people who never open a terminal.

The window (:mod:`.app`, Tkinter, which ships with Python) starts or finds the
daemon and exposes the main actions: connect, sync, build an Excel template
workbook, push to Google Sheets. The tray icon (:mod:`.tray`) needs the ``gui``
extra (pystray, Pillow). Both reach the daemon through :mod:`.api`.
"""
