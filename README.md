<div align="center">

# 📷 CamBridge

**Your iPhone becomes a wireless webcam for Windows.**

Capture live video in Safari on iPhone → stream it over private Wi-Fi →
publish it as the **OBS Virtual Camera** for Teams, Zoom and Meet.
Meeting audio stays on your laptop. No cloud, no accounts, no subscriptions.

[![Python](https://img.shields.io/badge/python-3.12%2B-blue?logo=python&logoColor=white)](pyproject.toml)
[![Platform](https://img.shields.io/badge/platform-Windows%2010%2F11-0078D4?logo=windows&logoColor=white)](README.md)
[![Tests](https://img.shields.io/badge/tests-56%20passing-brightgreen)](tests/)
[![License](https://img.shields.io/badge/license-MIT-lightgrey)](#license)

</div>

---

## How it works

```
 iPhone (Safari)                Windows laptop
 ┌──────────────┐   HTTPS/WSS  ┌─────────────────────────────────┐
 │ getUserMedia │ ──pairing──▶ │  HTTPS server + QR pairing       │
 │  (video only)│              │        │                        │
 │              │ ──WebRTC───▶ │  aiortc decode → BGR frames      │
 │              │   LAN only   │        │                        │
 │              │              │  latest-frame slot → paced 30fps│
 │              │              │        ▼                        │
 │              │              │  OBS Virtual Camera ──▶ Teams /  │
 │              │              │                     Zoom / Meet │
 └──────────────┘              └─────────────────────────────────┘
        ▲                                   ▲
        └──── headset audio never leaves ───┘  (stays on the laptop)
```

- **LAN-only media** — ICE server lists are explicitly empty; video never
  touches the internet.
- **Latest-frame slot** — a slow consumer drops stale frames instead of
  queuing latency; after 2 s without input the output shows a neutral slate.
- **One authenticated stream** — one-use QR tickets (60 s), constant-time
  credential checks, generation-checked callbacks so a dead peer can't
  resurrect.
- **Self-healing** — server watchdog closes stalled peers; the phone retries
  with 1→2→4→8 s backoff; stop at either end clears everything.

## Quick start

**Requirements:** Windows 10/11 x64 · OBS Studio (Virtual Camera component)
· Python 3.12+ · an iPhone on the same Wi-Fi

```powershell
# 1. Install
python -m venv .venv
.\.venv\Scripts\python.exe -m pip install -e ".[dev]"

# 2. One-time HTTPS trust (mkcert — see "iPhone setup" below)
winget install FiloSottile.mkcert
mkcert -install
mkcert -cert-file certs\cambridge.pem -key-file certs\cambridge-key.pem 192.168.1.3

# 3. Run
.\.venv\Scripts\python.exe -m cambridge run --cert certs\cambridge.pem --key certs\cambridge-key.pem
```

Scan the QR with the iPhone camera → **Preview camera** → **Start streaming**.
In OBS: **Tools → Start Virtual Camera**, then pick **OBS Virtual Camera** in
your meeting app.

## Commands

| Command | What it does |
|---|---|
| `cambridge run` | Full pipeline: pairing + WebRTC in, OBS camera out |
| `cambridge run --ui` | Same, with the desktop window (QR, preview, stats) |
| `cambridge serve` | Phone app only, no camera output |
| `cambridge pattern` | Synthetic test pattern → OBS camera (no phone needed) |
| `cambridge doctor` | Readiness check — Python, deps, certs, OBS, port |

```powershell
.\.venv\Scripts\python.exe -m pytest -q     # 56 tests, no hardware needed
```

## iPhone setup (one-time)

Safari requires HTTPS **and** a certificate the phone trusts. We use a
dedicated mkcert CA — never your machine's identity, easy to remove.

1. `mkcert -install` on the laptop (creates + trusts a local CA)
2. Issue the server cert for your laptop's LAN IP (see Quick start)
3. Transfer **only the public** `rootCA.pem` to the iPhone
   (`%LOCALAPPDATA%\mkcert\rootCA.pem` — find it via `mkcert -CAROOT`)
4. iPhone: install the profile, then **Settings → General → About →
   Certificate Trust Settings** → enable full trust for `mkcert`
5. Open `https://<laptop-ip>:8443/` — must load with **no warning**

> ⚠️ Never bypass a certificate warning. If one appears, the cert doesn't
> cover that address — re-issue it for the correct IP.

**Rollback:** iPhone → Settings → VPN & Device Management → remove profile,
disable trust. Laptop → `mkcert -uninstall`.

## Installer & packaged builds

Two standalone executables are built with PyInstaller (no Python needed):

- `dist\cambridge.exe` — CLI (`doctor`, `run`, `pattern`…)
- `dist\CamBridge.exe` — double-click launcher, auto-finds `certs\`

```powershell
.\.venv\Scripts\python.exe -m pip install ".[packaging]"
.\.venv\Scripts\python.exe -m PyInstaller --noconsole --onefile --name CamBridge `
    --add-data "src/cambridge/web;cambridge/web" `
    --collect-submodules aiortc packaging/gui_entry.py
```

For distribution to other people, `packaging/installer.iss` (Inno Setup)
produces a per-user installer that bundles the exes and runs
`packaging/setup.ps1` — it bootstraps mkcert, trusts the CA, detects the LAN
IP, issues certs and prints the iPhone steps. The iPhone root-cert trust is
the only manual step; iOS requires explicit user consent.

## Troubleshooting

| Symptom | Likely cause | Fix |
|---|---|---|
| `OBS Virtual Camera not found` | OBS not running / component missing | OBS → Tools → Start Virtual Camera |
| `Camera busy` | Another app holds the camera | Close camera apps; toggle Virtual Camera in OBS |
| Phone can't pair | Ticket expired (60 s) or reused | Regenerate the QR |
| Phone page won't open | Cert doesn't cover the IP, or CA untrusted | Re-issue cert for current IP; check trust settings |
| Stream freezes then recovers | Wi-Fi blip — expected | Slate shows after ~2 s; auto-retries 1→2→4→8 s |
| `WinError 10048` on port 8443 | Another CamBridge instance running | Close the other window/process |

Run `cambridge doctor` first — it checks every one of these conditions.

## Project layout

```
src/cambridge/
├── __main__.py    CLI commands (run / serve / pattern / doctor)
├── server.py      HTTPS routes, static assets, auth checks
├── session.py     one-use tickets, credentials, generation, expiry
├── hub.py         session ownership, frame slot wiring, watchdog
├── rtc.py         aiortc peer — LAN-only ICE, single video track
├── frames.py      decode → BGR letterbox, latest-frame slot
├── output.py      OBS Virtual Camera writer, pacing, cleanup
├── producer.py    paced output loops
├── desktop.py     Tkinter window (QR, preview, stats, controls)
├── doctor.py      readiness preflight
└── web/           Safari app + camera-check page (vanilla JS/CSS)
tests/             unit, loopback-WebRTC and API tests
docs/              design decisions + verification log (T01–T12)
packaging/         PyInstaller entries, setup.ps1, installer.iss
```

## Documentation

- [`docs/decisions.md`](docs/decisions.md) — why things are built this way
- [`docs/verification.md`](docs/verification.md) — measured test evidence
- [`PRD.md`](PRD.md) — full product requirements
- [`agent.md`](agent.md) — contributor/agent instructions

## License

MIT — see [LICENSE](LICENSE).

---

<div align="center">
Built as a learning project — every milestone documents the engineering
concepts underneath.
</div>
