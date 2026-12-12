#!/usr/bin/env python3
"""PyInstaller entry point (kept tiny so relative imports are bundled)."""

import sys

from distrohopper.cli import main

if __name__ == "__main__":
    # A desktop launcher starts the binary with no arguments: open the GUI.
    argv = sys.argv[1:] or ["gui"]
    raise SystemExit(main(argv))
