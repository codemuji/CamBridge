# Design decisions

Short log of meaningful choices and their tradeoffs. Newest last.

## 2026-12-18 — Milestone 0 scaffolding

### Pattern is a pure function of elapsed time

`PatternSource.frame(elapsed)` takes the elapsed seconds explicitly rather than
reading a clock internally. Tradeoff: callers must track time, but tests become
deterministic — `frame(2.5)` always returns the identical array, and the pacing
loop can use an injected fake clock. A hidden clock would make "does the marker
move?" tests flaky.

### Deadline pacing, not fixed sleep

`producer.stream_pattern` sleeps until `next_deadline` rather than sleeping a
fixed `1/fps` after each send. If frame production ever exceeds the period, the
deadline falls behind and the loop sends immediately instead of bursting to
catch up — `next_deadline` advances exactly once per frame sent. This mirrors
how OS periodic timers work and keeps output rate honest under load. Tradeoff:
under sustained overload the effective rate degrades gracefully toward the
producer's real speed rather than queuing stale frames.

### BGR end-to-end

iPhone/Safari decode paths and meeting apps commonly work in BGR on Windows;
pyvirtualcam's OBS backend accepts `PixelFormat.BGR` directly, so the pattern
generator emits BGR and no channel swap happens in the hot path. Tradeoff:
BGR is slightly less common in Python imaging examples, so the conversion
(`RGB -> BGR` via channel reversal) is explicit and tested.

### Sink owns nothing; producer owns close

`stream_pattern` closes the sink in a `finally`, so a send failure or
`KeyboardInterrupt` can never leak the OBS camera handle. `open()` stays with
the caller (`cmd_pattern`), keeping "who opens" and "who closes" in one
readable place per layer. Tradeoff: callers must not call `stream_pattern`
twice on the same sink without reopening — documented in the docstring.

### Error classification is best-effort

pyvirtualcam raises a single `RuntimeError` aggregating backend errors, and the
OBS backend cannot always distinguish "device not found" from "device busy".
`OutputUnavailable.kind` classifies by message keywords; `unknown` prints both
checks rather than guessing. Tradeoff: keyword matching is brittle if upstream
rewords errors — acceptable for a personal tool, revisit if it misleads.

### Python 3.14 instead of the planned 3.12

The PRD targets 3.12 x64, but this machine only has Python 3.14.2 installed and
`py -3.12` finds no runtime. All dependencies (numpy 2.5.5, pillow 13.0.0,
pyvirtualcam 0.15.0, pytest 9.2.0) installed and tested on 3.14. Tradeoff:
3.14 is newer than the PRD's compatibility target; before Milestone 5
packaging, verify on 3.12 or record 3.14 as the tested version in
docs/verification.md.

## 2026-12-18 — Milestone 1 scaffolding

### stdlib http.server for M1, FastAPI deferred

The check page is static files plus `/api/ping`; `ThreadingHTTPServer` +
`ssl.SSLContext` covers it with zero new dependencies and keeps desktop,
network and output concerns separable for tests. Tradeoff: M2's authenticated
JSON endpoints will be hand-rolled (body size limits, JSON validation) — if
that gets awkward, swap the handler for FastAPI/uvicorn behind the same
`make_server` seam. The seam is the handler class, not the framework.

### Bind to the selected private IP, not 0.0.0.0

`serve` binds `ThreadingHTTPServer` to the detected RFC1918 address
(`192.168.1.3` on this machine), never all interfaces. The phone reaches the
laptop on the LAN; other interfaces (VPN, virtual adapters) can't serve the
page at all. Tradeoff: `--host` must be passed explicitly if the preferred
adapter isn't first in `getaddrinfo` order — `private_ipv4_addresses()`
returns all candidates and `serve` errors clearly when none exist.

### getUserMedia constraints target 720p30 but accept anything

The phone page requests `1280x720@30` with `ideal` (not `exact`) constraints
plus `facingMode: environment` first. `ideal` means the browser negotiates the
closest supported mode instead of failing — matching PRD F04 ("accept
negotiated alternatives and show actual values"). The page displays the real
`track.getSettings()` values so a lower-resolution phone is visible, not
silent.

### Stop on visibilitychange, resume only by tap

When Safari hides the page we stop all tracks immediately and require a fresh
user gesture to preview again — implementing the PRD's "no hidden restart"
rule early, before Milestone 4's fuller recovery logic exists. Tradeoff:
brief app-switches interrupt preview; acceptable and safer than autoplay
capture in background.

## 2026-12-18 — Milestone 2: authenticated stream

### stdlib HTTP + dedicated asyncio loop thread

`serve` keeps `ThreadingHTTPServer` (sync) for static files and JSON routes,
while `StreamHub` owns an `asyncio` loop on a daemon thread for aiortc work.
Handlers bridge via `run_coroutine_threadsafe`. Tradeoff: two threading models
in one process, but each stays simple — no async rewrite of static file
serving, and WebRTC gets a proper event loop. If contention appears, FastAPI
+ uvicorn is the documented escape hatch.

### Tickets in the URL fragment, never the path

The QR URL is `https://ip:port/#ticket=...`. Fragments are never transmitted
in HTTP requests — only the page's JS reads `location.hash` and POSTs the
ticket explicitly, then `history.replaceState` erases it. This means the
ticket can't leak via server logs, Referer headers, or browser history on
the laptop side. Tradeoff: requires JS (fine — the whole page is JS anyway).

### Regenerate = press Enter in the serve terminal

A stdin watcher issues a fresh ticket and prints a new QR; `issue_ticket`
clears all outstanding tickets so old codes die instantly (F02). Tradeoff:
no desktop UI yet — Milestone 3/5 replaces this with proper controls; for M2
device testing the terminal is enough and keeps the change small.

### Windows SO_REUSEADDR port hijack guarded

`ThreadingHTTPServer` defaults `allow_reuse_address=True`, which on Windows
uses `SO_REUSEADDR` semantics that let a *second* process bind the same port
and silently steal half the connections — we hit exactly this when an old
`serve` process was still running. `_CamBridgeHTTPServer` sets it False so a
duplicate instance fails loudly.

### aiortc on Python 3.14 works

aiortc 1.17.2 + PyAV 19.1.0 installed and the loopback peer test passes —
two in-process RTCPeerConnections negotiate over host ICE candidates with
explicit `iceServers=[]` and deliver changing frames. Codec chosen by
negotiation (VP8/VP9/H264 depending on support); recorded here per PRD §5.

## 2026-12-18 — Milestone 3: real camera feed

### Latest-frame slot, not a queue

`LatestFrameSlot` holds exactly one BGR frame plus generation/sequence/
receive-time. Video is latest-wins: a bounded queue would add latency under
load, while a slot makes a slow consumer skip obsolete frames naturally.
`put` accepts only the *exact armed generation* — `begin(gen)` on new peer,
`clear()` disarms on stop/peer-loss, so a frame in flight from a dead peer
can never be published (the PRD's "recheck generation before publishing").
Tradeoff: we lose frames by design under backpressure; `dropped`/`rejected`
counters keep that visible instead of silent.

### Conversion happens once, on the decode consumer

`video_frame_to_bgr` runs inside the hub's frame callback: `reformat` to
rgb24 (handles yuv420p/nv12 whatever the decoder picked), `to_ndarray`,
letterbox via PIL into the fixed 1280x720 canvas, BGR contiguous output.
Downstream (slot, output loop, pyvirtualcam) never sees YUV or odd strides.
Tradeoff: ~2-5 ms of CPU on the asyncio loop per frame — acceptable at
720p30 on this hardware; if it ever stutters, move conversion to a dedicated
worker with a depth-1 handoff (documented, not built yet).

### `run` opens the camera before networking

`cmd_run` opens the OBS sink first, so a missing/busy camera fails in
milliseconds with guidance instead of after pairing. The output thread
(`stream_slot`) starts immediately publishing the neutral slate — the
meeting sees "waiting for phone" before any frame arrives, and again within
2 s of input loss (F07). Tradeoff: `serve` and `run` share setup code but
`run` can't be used for pure API debugging — that's what `serve` is for.

## 2026-12-18 — Milestone 4: recovery and shutdown

### Two deadline owners, one per side

The PRD's state table splits recovery across both peers on purpose: the
**server watchdog** (1 s ticks on the hub loop) owns transport deadlines —
no decoded frame for 5 s closes the peer, loss exceeding 30 s revokes the
session — while the **phone owns retries** (backoff 1/2/4/8 s, capped).
Neither side can resurrect a stopped session: stop/revoke clears the slot's
armed generation and kills credentials, so late frames and stale offers die
at the generation check. Tradeoff: two clocks must agree on "loss" — we use
`time.monotonic` on both sides and treat heartbeat-401 as the authoritative
revocation signal.

### Generation = exact-match arming, not a floor

`LatestFrameSlot.begin(gen)` arms exactly one generation; `put` rejects
everything else. A monotonic floor nearly got this wrong in review (a new
session's generation can restart lower). Exact match is simpler and can't be
fooled by an in-flight frame from a dead peer. Tradeoff: generations must be
unique per attempt — the phone increments per offer, the hub rejects
`generation < session.generation` with 409.

### replaceTrack for lens switch (device-verified fix)

Switching lenses now acquires the new camera first, then
`RTCRtpSender.replaceTrack()` — same m-line, same generation, no
renegotiation. Verified on iPhone 11: stream survives repeated switches.
Tradeoff: `replaceTrack` doesn't renegotiate codec/resolution constraints;
if the new lens negotiates a very different mode, a future improvement is a
full re-offer behind the same retry path.

### aiortc API drift caught by tests

aiortc 1.17 renamed event unsubscription (`off` -> `remove_listener`) and
parses SDP leniently (garbage "succeeded"). Tests caught both: listener API
fixed, plus an explicit `v=0`/`m=` shape check before aiortc sees the SDP.
Lesson recorded: pin behavior with tests, not API assumptions.

### PyInstaller onefile packaging (M5 groundwork)

`dist/cambridge.exe` built via `--onefile --add-data src/cambridge/web;cambridge/web
--collect-submodules aiortc`. Web assets stay path-based (`Path(__file__).parent
/ "web"`), which resolves inside the `_MEIPASS` bundle — verified: bundled exe
serves `/` and `/app.js` (HTTP 200) and `doctor` runs without a venv. Certs and
key stay external files (never baked in). Tradeoff: onefile extracts ~100 MB to
temp on each launch (~1 s startup cost) and Windows Defender may flag unsigned
binaries; a future option is onedir + Authenticode signing.

### UI redesign + installer path (M5)

Phone web UI and desktop window share one dark design language (palette kept
in sync between `web/check.css` :root and `desktop.py` constants). Tkinter was
kept per user choice: polish = consistent spacing, hover buttons, status pill
with live indicator — not CSS motion. Phone UI got the fuller treatment:
status pill with pulsing live dot, card surfaces, staggered entrance,
`prefers-reduced-motion` respected, 52px touch targets kept (PRD F03).

Distribution (Option A chosen): `packaging/setup.ps1` bootstraps mkcert
(winget fallback to manual), runs `mkcert -install`, detects the LAN IP
(excluding virtual adapters), issues the cert into `<app>\certs\`, copies
`rootCA.pem` beside it with its SHA-256 fingerprint, and prints the iPhone
trust steps. `packaging/installer.iss` (Inno Setup 6, per-user install, no
admin) bundles both exes + setup.ps1 and offers a post-install run.
The iPhone root-CA trust remains a manual ~1-minute step — Apple requires
explicit consent; no installer can automate it.
