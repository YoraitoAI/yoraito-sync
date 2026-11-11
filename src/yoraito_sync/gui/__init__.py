"""yoraito-sync GUI: a window and a tray icon for people who never open a terminal.

The window (:mod:`.app`, Tkinter, which ships with Python) starts or finds the
daemon and covers what the installed app needs without a command line: connect
any accounting system, Google and Microsoft; sync and read the sync log; build
an Excel template workbook; push to Google Sheets and Excel for the web; the
install key; an AI assistant's setup; and an administrator's Settings dialog.
The tray icon (:mod:`.tray`) needs the ``gui`` extra (pystray, Pillow). Both
reach the daemon through :mod:`.api`; :mod:`.instance` keeps it to one window.
"""
