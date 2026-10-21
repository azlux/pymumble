"""Load the bundled Opus DLL before opuslib asks Windows to resolve it."""

import ctypes
import os
import sys


def load_bundled_opus():
    """Make a local opus.dll available to opuslib on Windows."""
    if sys.platform != "win32":
        return

    candidates = []
    configured_path = os.environ.get("PYMUMBLE_OPUS_DLL")
    if configured_path:
        candidates.append(configured_path)
    candidates.append(os.path.join(os.getcwd(), "opus.dll"))
    bundled_dir = getattr(sys, "_MEIPASS", os.path.dirname(sys.executable))
    candidates.append(os.path.join(bundled_dir, "opus.dll"))

    for path in candidates:
        if not os.path.isfile(path):
            continue
        try:
            os.add_dll_directory(os.path.dirname(os.path.abspath(path)))
        except (AttributeError, OSError):
            pass
        ctypes.WinDLL(os.path.abspath(path))
        return


load_bundled_opus()