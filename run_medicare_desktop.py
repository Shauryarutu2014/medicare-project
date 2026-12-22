"""PyInstaller / development entry point:  python run_medicare_desktop.py"""
import sys

from medicare_windows.main import main

if __name__ == "__main__":
    sys.exit(main())
