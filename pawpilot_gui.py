"""Double-click / PyInstaller entry point for the PawPilot GUI.

``pawpilot/gui.py`` uses package-relative imports, so it cannot be run as a
loose script; this launcher can (``python pawpilot_gui.py``), and it is what
``build_gui.py`` feeds to PyInstaller.
"""
from pawpilot.gui import main

if __name__ == "__main__":
    raise SystemExit(main())
