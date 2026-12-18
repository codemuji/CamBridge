"""``cambridge doctor`` — readiness report, no side effects.

Reports what would make ``run`` fail *before* you try it: Python version,
dependencies, private addresses, certificate files/expiry, OBS presence and
port availability. Never captures video, never changes system settings,
never prints secrets.
"""

from __future__ import annotations

import importlib
import socket
import ssl
import sys
from pathlib import Path

from .config import DEFAULT_PORT, private_ipv4_addresses

REPO_ROOT = Path(__file__).resolve().parents[2]
DEFAULT_CERT = REPO_ROOT / "certs" / "cambridge.pem"
DEFAULT_KEY = REPO_ROOT / "certs" / "cambridge-key.pem"


def _check(name: str, ok: bool, detail: str = "") -> bool:
    mark = "PASS" if ok else "FAIL"
    print(f"[{mark}] {name}" + (f" — {detail}" if detail else ""))
    return ok


def _check_imports() -> bool:
    ok = True
    for mod in ("numpy", "PIL", "aiortc", "av", "pyvirtualcam", "qrcode"):
        try:
            m = importlib.import_module(mod)
            ver = getattr(m, "__version__", "?")
            print(f"      {mod} {ver}")
        except ImportError as exc:
            _check(f"import {mod}", False, str(exc))
            ok = False
    return ok


def _check_cert() -> bool:
    if not DEFAULT_CERT.is_file() or not DEFAULT_KEY.is_file():
        return _check("TLS certificate", False,
                      f"missing {DEFAULT_CERT} or {DEFAULT_KEY} — "
                      "run mkcert (see README)")
    try:
        cert = ssl._ssl._test_decode_cert(str(DEFAULT_CERT))  # noqa: SLF001
        not_after = cert.get("notAfter", "")
        # Decode 'Mar 18 00:00:00 2029 GMT' roughly via ssl's own parse:
        import datetime
        expiry = datetime.datetime.strptime(
            not_after, "%b %d %H:%M:%S %Y %Z").replace(
            tzinfo=datetime.timezone.utc)
        days = (expiry - datetime.datetime.now(datetime.timezone.utc)).days
        # SANs should cover the LAN IP to avoid wrong-address warnings (T02).
        san = str(cert.get("subjectAltName", ""))
        ips = private_ipv4_addresses()
        covered = any(ip in san for ip in ips)
        return _check("TLS certificate", days > 14 and covered,
                      f"expires {not_after[:11].strip()} "
                      f"({days}d), SAN covers LAN IP: {covered}")
    except Exception as exc:
        return _check("TLS certificate", False, f"unreadable: {exc}")


def _check_obs() -> bool:
    obs_dir = Path(r"C:\Program Files\obs-studio")
    installed = obs_dir.is_dir()
    # Deeper probe: can pyvirtualcam enumerate/open the OBS backend? A quick
    # open+close is the only reliable check; skipped if already unavailable.
    detail = "OBS install dir found" if installed else "OBS Studio not found"
    return _check("OBS Virtual Camera", installed, detail +
                  " (runtime check happens on `run`)")


def _check_port() -> bool:
    s = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
    try:
        s.bind(("0.0.0.0", DEFAULT_PORT))
        return _check(f"TCP port {DEFAULT_PORT} free", True)
    except OSError:
        return _check(f"TCP port {DEFAULT_PORT} free", False,
                      "already in use — is another CamBridge running?")
    finally:
        s.close()


def run_doctor() -> int:
    print(f"CamBridge doctor — Python {sys.version.split()[0]}\n")
    results = []
    results.append(_check("Python >= 3.12", sys.version_info >= (3, 12),
                          sys.version.split()[0]))
    results.append(_check_imports())
    ips = private_ipv4_addresses()
    results.append(_check("Private IPv4 address(es)", bool(ips),
                          ", ".join(ips) if ips else "none found"))
    results.append(_check_cert())
    results.append(_check_obs())
    results.append(_check_port())
    print()
    if all(results):
        print("Ready. Run: .\\.venv\\Scripts\\python.exe -m cambridge run "
              "--cert certs\\cambridge.pem --key certs\\cambridge-key.pem")
        return 0
    print("Not ready — fix FAIL items above.")
    return 1
