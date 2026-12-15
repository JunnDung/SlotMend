"""PyInstaller standalone Windows executable entrypoint for SlotMend."""

from __future__ import annotations

import sys

from slotmend.cli import main

if __name__ == "__main__":
    # When double-clicked with no arguments, launch localhost server and open browser
    argv = sys.argv[1:] if len(sys.argv) > 1 else ["serve", "--open-browser"]
    raise SystemExit(main(argv))
