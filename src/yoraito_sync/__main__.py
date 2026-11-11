"""Entry point for `python -m yoraito_sync` and PyInstaller.

The installed app has no command line: it opens the window, whatever else is on
the command line, with one exception. ``yoraito-sync.exe mcp`` runs the MCP
server over stdio, which is what an AI client starts once the window's
**Set up AI assistant...** snippet is in its settings (``cli.mcp_config``).
"""

import sys


def main(argv: list[str] | None = None) -> None:
    args = sys.argv[1:] if argv is None else argv
    if args == ["mcp"]:
        from yoraito_sync.cli import main as cli_main

        cli_main(["mcp"])
        return
    from yoraito_sync.gui.app import main as gui_main

    gui_main()


if __name__ == "__main__":
    main()
