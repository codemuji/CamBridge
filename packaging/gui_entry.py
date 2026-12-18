"""Double-click entry point: launch ``cambridge run --ui`` with no console.

Build with ``pyinstaller --noconsole``. Certs are discovered next to the exe
(``dist/certs/``) or in the current working directory (``./certs/``).
"""

from __future__ import annotations

import sys
from pathlib import Path


def _find_certs() -> tuple[str, str] | None:
    roots = []
    if getattr(sys, "frozen", False):
        roots.append(Path(sys.executable).resolve().parent)
    roots.append(Path.cwd())
    for root in roots:
        pem = root / "certs" / "cambridge.pem"
        key = root / "certs" / "cambridge-key.pem"
        if pem.is_file() and key.is_file():
            return str(pem), str(key)
    return None


def _show_error(message: str) -> None:
    try:
        import tkinter.messagebox as mb
        mb.showerror("CamBridge", message)
    except Exception:
        pass


def main_entry() -> int:
    from cambridge.__main__ import main

    certs = _find_certs()
    if certs is None:
        _show_error(
            "Certificates not found.\n\n"
            "Put the certs folder next to CamBridge.exe "
            "(containing cambridge.pem and cambridge-key.pem),\n"
            "or run it from the CamBridge project folder.\n\n"
            "See README.md for mkcert setup."
        )
        return 2

    rc = main(["run", "--ui", "--cert", certs[0], "--key", certs[1]])
    if rc:
        _show_error(f"CamBridge exited with code {rc}.\n"
                    "Check that OBS Virtual Camera is available and port "
                    "8443 is free.")
    return rc


if __name__ == "__main__":
    raise SystemExit(main_entry())
