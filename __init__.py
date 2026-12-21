"""Installed entry point for DesignVerify."""
from pathlib import Path
import sys


def main():
    # Existing standalone scripts import siblings from tools/. Give the command
    # that same search path without installing generic modules like 'build'.
    sys.path.insert(0, str(Path(__file__).resolve().parent / "tools"))
    try:
        from .tools.cli import main as run

        sys.stdout.reconfigure(errors="backslashreplace")
        sys.stderr.reconfigure(errors="backslashreplace")
        return run()
    finally:
        sys.path.pop(0)
