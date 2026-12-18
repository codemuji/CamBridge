# Verification log

PRD section 8 test IDs. One row per run; failed results stay visible until a
rerun provides new evidence. Environment: Windows, Python 3.14.2, numpy 2.5.5,
Pillow 13.0.0, pyvirtualcam 0.15.0, pytest 9.2.0.

| Test ID | Date and environment | Expected | Observed | Result | Next action |
|---|---|---|---|---|---|
| T01 | Windows target pending | Moving clock in Teams and Zoom | Pattern confirmed streaming to OBS Virtual Camera on this machine (user report, 2026-12-18). Google Meet shows the feed but self-preview appears horizontally mirrored — likely Meet's local self-view mirroring, not an outgoing flip (asymmetric LEFT/RIGHT labels exist to detect this). Teams/Zoom and a remote-participant check pending | Partial | Verify remote (non-self) view is unmirrored; check Teams and Zoom previews separately |
| T02 | iPhone 11, iOS Safari, 2026-12-18, Windows laptop 192.168.1.3 | Valid address works, wrong address fails before capture | mkcert CA trusted on iPhone; `https://192.168.1.3:8443/` loads with no warning; diagnostics PASS; camera preview works (user report) | Pass | Re-check if LAN IP changes (cert is IP-bound) |
| T03 | iPhone 11, iOS Safari, 2026-12-18 | No transmission before Start; one video track after consent | Preview → Start streaming on device; phone showed "Live to laptop"; laptop received frames (`audio:false` constraint, single video track accepted — audio/extra tracks stopped in `_on_track`). Deny→retry path still untested on device | Pass | Exercise deny→retry once on iPhone |
| T04 | iPhone 11 + unit/loopback, 2026-12-18 | Exactly one authorized owner; no takeover | Real QR pair → credential → offer → answer → live video on device. Unit-tested: expired/replayed/competing claims (403), stale generation (409), bad SDP (400), oversized body (413), origin mismatch (403), missing auth (401), rate limit (429). mDNS/ICE resolved successfully on this router — PRD open question answered for this network | Pass | Retest if router/SSID changes |
| T05 | iPhone 11 + laptop, 2026-12-18 | Natural proportions, correct orientation, readable text | `run` shows live phone feed in OBS Virtual Camera. Lens switch mid-stream fixed via `replaceTrack` — user confirmed working (2026-12-18). Portrait orientation and printed-text checks pending | Partial | Check portrait orientation and text readability on device |
| T06 | Pending | Slate by 2 s; short outage recovers; long outage needs scan | Watchdog implemented (5 s stall→close peer, 30 s loss→revoke); phone retry owner with 1/2/4/8 s backoff; unit-tested, not yet exercised on device | Pending | Cut Wi-Fi 5 s during `run`; verify slate + auto-recovery; repeat >30 s for revoke |
| T07 | Pending | Stop from both ends clears output; no auto-restart | `/api/stop` revokes + closes peer; phone Stop does same; slot disarms so no stale frames publish. Unit-tested | Partial | Tap Stop on phone and laptop separately during live video |
| T08–T12 | Pending | See PRD section 8 | Later milestones | Pending | — |
| — | 2026-12-18 | `doctor` reports readiness | All checks PASS (Python 3.14.2, deps, 192.168.1.3, cert valid 820d covering LAN IP, OBS dir, port free) | Pass | — |
| — | 2026-12-18 | `run --ui` desktop window | Server+output threads up, `/api/ping` 200; Tk window opened on desktop | Partial | Confirm QR/preview/stats render correctly in the window |
| — | iPhone 11 + laptop, 2026-12-18 | Live stats during `run` | Measured: in≈29.9 fps, out≈29.9–30.1 fps, frame_age≈25–38 ms, drops accumulating (~6/s — expected: slot is latest-wins, ~half of equal-rate puts get replaced before the 30 Hz read), slate% falls as live frames accumulate | Pass (observed) | Watch drops under Wi-Fi stress; aim <10% |

## Milestone 0 automated results

| Check | Command | Result |
|---|---|---|
| Unit tests | `.venv\Scripts\python.exe -m pytest -q` | 53 passed — 2026-12-18 |
| Serve routing/content | `pytest tests/test_server.py` | Passed — page, assets, ping, 404/traversal, headers, POST rejection — 2026-12-18 |
| Live server smoke | `serve --insecure-http` + curl | `/api/ping` JSON OK, `/` 200 HTML, traversal 404, bound to 192.168.1.3 only — 2026-12-18 |
| TLS smoke | `serve --cert/--key` + openssl s_client | HTTPS `/api/ping` 200, cert chain `Verify return code: 0` against mkcert rootCA — 2026-12-18 |
| Pattern shape/layout | `pytest tests/test_pattern.py` | Passed — 2026-12-18 |
| Pacing (fake clock) | `pytest tests/test_output.py` | Passed — 30 frames in ~1.0 s simulated, no bursts under slow producer — 2026-12-18 |
| Cleanup on failure | `pytest tests/test_output.py::test_sink_closed_on_send_failure` | Passed — sink closed via `finally` — 2026-12-18 |
| Real backend open | `pytest -m hardware` | Passed — OBS Virtual Camera opened/closed via pyvirtualcam — 2026-12-18 |
| CLI failure path | `python -m cambridge pattern` | Exit 2 with install guidance — 2026-12-18 |

## Outstanding device checks (Milestone 0)

- OBS Studio installed and Virtual Camera startable on the Acer laptop.
  Confirmed 2026-12-18: pyvirtualcam opens "OBS Virtual Camera" successfully.
- `pattern` visible and *moving* in OBS preview and in Teams/Zoom device
  settings (colors correct, LEFT/RIGHT readable, ms clock advancing) —
  still pending a human look at the preview.
- First experiment now runnable: `--producer-fps 5` decouples generation rate
  from camera rate. Note: pyvirtualcam's OBS backend may internally repeat or
  timestamp frames — observe whether the marker is jumpy in the meeting preview
  and record the result here.
| — | 2026-12-18 | Packaged `cambridge.exe` standalone | Built with PyInstaller 6.22; `doctor` runs w/o venv (cert FAIL = expected, relative paths), `serve --insecure-http` serves bundled web assets (200 on `/`, `/app.js`) | Partial | Full `run` from exe + T01–T12 on packaged build |
| — | 2026-12-18 | `CamBridge.exe` double-click launch | Windowed exe auto-finds `dist/certs/`, opens UI + HTTPS + OBS camera; fixed `sys.stdin=None` crash in windowed mode | Pass | T01–T12 on packaged build |
