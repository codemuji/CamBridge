# CamBridge

Personal wireless webcam: capture live video from an iPhone in Safari, send it
to a Windows laptop over private Wi-Fi, and publish it as the OBS Virtual
Camera for Teams and Zoom. Headset audio stays on the laptop.

> Status: **Milestones 0–4 implemented** — iPhone → WebRTC → OBS Virtual Camera
> works end-to-end on real hardware. Remaining: long-run device tests (T06–T12)
> and release verification. See `docs/verification.md`.

## Requirements

- Windows 10/11 x64
- Python 3.12+ (developed on 3.14)
- [OBS Studio](https://obsproject.com) with its Virtual Camera component
  (required only for real output, not for tests)

## Setup

```powershell
py -3.12 -m venv .venv          # or: python -m venv .venv
.\.venv\Scripts\python.exe -m pip install -e ".[dev]"
```

## Commands

```powershell
# Run the test suite (no hardware needed)
.\.venv\Scripts\python.exe -m pytest -q

# Send the moving test pattern to OBS Virtual Camera (30 FPS, 1280x720)
.\.venv\Scripts\python.exe -m cambridge pattern

# Same, at a different rate — see docs/decisions.md for the 5 FPS experiment
.\.venv\Scripts\python.exe -m cambridge pattern --producer-fps 5

# Full pipeline (Milestone 3): pair phone over HTTPS, stream WebRTC,
# publish OBS Virtual Camera. Neutral slate until the first phone frame.
.\.venv\Scripts\python.exe -m cambridge run --cert certs\cambridge.pem --key certs\cambridge-key.pem

# Desktop window mode (QR, preview, stats, Stop/Quit buttons)
.\.venv\Scripts\python.exe -m cambridge run --ui --cert certs\cambridge.pem --key certs\cambridge-key.pem

# Readiness check — no side effects
.\.venv\Scripts\python.exe -m cambridge doctor

# Serve only the phone app, no camera output (Milestone 2 debugging)
.\.venv\Scripts\python.exe -m cambridge serve --cert certs\cambridge.pem --key certs\cambridge-key.pem

# Layout-only test without TLS (camera preview will NOT work — Safari needs HTTPS)
.\.venv\Scripts\python.exe -m cambridge serve --insecure-http
```

In OBS: **Tools → Start Virtual Camera** must be running (or the camera
started once in a previous session). Then pick **OBS Virtual Camera** in
Teams/Zoom device settings. Press `Ctrl+C` in the terminal to stop; the camera
handle is released automatically.

## Troubleshooting

| Symptom | Likely cause | Fix |
|---|---|---|
| `OBS Virtual Camera device not found` | OBS not installed / virtualcam component missing | Install OBS, then Tools → Start Virtual Camera |
| `dependencies are not installed in this Python` | Ran system `python` instead of the venv | Use `.\.venv\Scripts\python.exe` for every command |
| Camera opens but picture is black/frozen | Pattern not running or wrong device selected | Confirm `pattern` is running; check the selected camera in the meeting app |
| `busy` / access errors | Another app holds the camera | Close camera apps; toggle Virtual Camera off/on in OBS |

If the error is ambiguous the program prints both checks — the OBS backend
cannot always tell "missing" from "busy".

## iPhone setup (Milestone 1)

Safari only allows camera access in a **secure context** — the page must be
served over HTTPS with a certificate the phone trusts. We use a dedicated
local CA via [mkcert](https://github.com/FiloSottile/mkcert). No private keys
are stored in this repository; keep certs outside it (the `certs/` dir is
git-ignored).

### One-time laptop setup

```powershell
winget install FiloSottile.mkcert
mkcert -install                      # creates a local CA, trusts it in Windows
# (a Java cacerts error at the end is harmless — we don't use Java)

mkdir certs
# Use YOUR laptop IP from `ipconfig` / `serve` output:
mkcert -cert-file certs/cambridge.pem -key-file certs/cambridge-key.pem 192.168.1.3 localhost 127.0.0.1
# NOTE: in PowerShell use backslashes; certs/cambridge.pem also works.
```

If your LAN IP changes later, re-issue the cert for the new IP and regenerate
the QR/pairing link.

### One-time iPhone setup

1. The CA root is at `mkcert -CAROOT` (on this machine:
   `C:\Users\codemuji\AppData\Local\mkcert\rootCA.pem`).
2. Transfer **only the public cert** to the iPhone (AirDrop, email, or USB).
   Verify its fingerprint against the laptop before installing:
   `Get-FileHash <path-to-rootCA.pem> -Algorithm SHA256` on Windows vs
   any SHA-256 tool on the phone.
3. iPhone: Settings → install the profile (it appears after opening the file),
   then **Settings → General → About → Certificate Trust Settings** →
   enable full trust for the mkcert root.
4. Open `https://192.168.1.3:8443/` in Safari — must load with **no warning**.
   Never bypass a certificate warning; if one appears, the cert doesn't cover
   this address.

### Removal / rollback

- iPhone: Settings → General → VPN & Device Management → remove the profile;
  Certificate Trust Settings → disable the root.
- Windows: `mkcert -uninstall` removes the local CA from the trust store.

## Project layout

See `agent.md` for the target repository map. Currently implemented:

- `src/cambridge/pattern.py` — synthetic 1280×720 BGR test pattern
- `src/cambridge/output.py` — sink interface, fake sink, OBS writer
- `src/cambridge/producer.py` — paced output loops (`stream_pattern`, `stream_slot`)
- `src/cambridge/frames.py` — decode → BGR letterbox, latest-frame slot
- `src/cambridge/rtc.py` — aiortc peer (LAN-only ICE, single video track)
- `src/cambridge/session.py` / `hub.py` — pairing tickets, session ownership, watchdog
- `src/cambridge/server.py` — HTTPS routes + static phone assets
- `src/cambridge/desktop.py` — Tkinter window (QR, preview, stats, Stop/Quit)
- `src/cambridge/doctor.py` — readiness preflight
- `src/cambridge/web/` — Safari app (`app.*`) and check page (`check.*`)
- `tests/` — unit, loopback WebRTC and API tests
- `docs/` — design decisions and verification log

## Packaging (Windows executable)

A standalone `cambridge.exe` is built with PyInstaller — no Python install
needed on the target machine:

```powershell
.\.venv\Scripts\python.exe -m pip install pyinstaller
.\.venv\Scripts\python.exe -m PyInstaller --onefile --name cambridge `
    --add-data "src/cambridge/web;cambridge/web" `
    --collect-submodules aiortc packaging/cambridge_entry.py
# Result: dist\cambridge.exe
```

Then, from any directory containing `certs\` (certs stay external — never
bake them into the exe):

```powershell
.\dist\cambridge.exe doctor
.\dist\cambridge.exe run --cert certs\cambridge.pem --key certs\cambridge-key.pem
```

### Double-click launcher

`dist\CamBridge.exe` (built from `packaging/gui_entry.py` with
`--noconsole`) launches `run --ui` directly — no console window. It finds
certs at `<exe-dir>\certs\` first, then `./certs\` in the current directory,
so either copy the `certs` folder next to the exe or run it from the project
folder. Missing certs or a failed start show a message box instead of a
vanishing console.

Build both:

```powershell
.\.venv\Scripts\python.exe -m PyInstaller --onefile --name cambridge `
    --add-data "src/cambridge/web;cambridge/web" `
    --collect-submodules aiortc packaging/cambridge_entry.py
.\.venv\Scripts\python.exe -m PyInstaller --noconsole --onefile --name CamBridge `
    --add-data "src/cambridge/web;cambridge/web" `
    --collect-submodules aiortc packaging/gui_entry.py
```

`build/` and `dist/` are git-ignored. OBS Studio remains a separate
prerequisite — the exe cannot install it.

### Installer (for other users)

`packaging/installer.iss` builds a per-user Inno Setup installer
(`ISCC.exe packaging\installer.iss` → `packaging\Output\CamBridgeSetup.exe`)
that installs to `%LOCALAPPDATA%\Programs\CamBridge` — no admin rights.

After install it runs `setup.ps1`, which:

1. Installs mkcert via winget if missing
2. Runs `mkcert -install` (trusts the local CA on Windows)
3. Detects the LAN IP (skipping virtual adapters) and issues
   `certs\cambridge.pem` / `cambridge-key.pem`
4. Copies `rootCA.pem` + prints its SHA-256 fingerprint
5. Prints the one-time iPhone steps: transfer `rootCA.pem` → install
   profile → enable full trust in Certificate Trust Settings

The iPhone trust step cannot be automated — iOS requires the user to
explicitly consent to a root CA. Everything else is hands-off.

## Milestone roadmap

0. **Prove Windows can consume frames** — done (T01 partial: Meet self-view mirrored; remote view + Zoom pending)
1. **Prove phone capture** — done (T02, T03 pass on iPhone 11 / Safari)
2. **One authenticated WebRTC stream** — done (T04 pass)
3. **Feed the real camera** — done; T05 partial (lens switch fixed via `replaceTrack`; orientation/text check pending)
4. **Recovery and shutdown** — implemented; T06–T12 device tests pending
5. **Verify and distribute** — exe builds and runs standalone; T01–T12 evidence collection in progress
