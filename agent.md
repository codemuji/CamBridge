# CamBridge | Instructions for the coding agent

Read [PRD.md](PRD.md) before implementing. These instructions describe a new project. Treat commands, paths and tests below as targets to create unless the repository already provides them. Inspect existing files and respect the user's changes.

## Mission

Help Rajat build and understand a personal wireless webcam. Capture live video from an iPhone 11 in Safari, send it to his Windows laptop over private Wi-Fi and publish a selectable OBS Virtual Camera for Teams and Zoom. Keep headset audio on the laptop. Prioritize a reliable hour-long call, low delay and clear stop behavior.

Rajat knows web development and is learning Python and systems engineering. Explain each milestone in plain language. Trace one frame from input to output, identify what owns each resource and show one experiment that demonstrates why the design matters. Keep learning notes brief and tied to running code.

## Working agreement

- Read the current task, PRD sections 4 and 8, repository guidance and the latest test results. Check the platform before choosing commands.
- Begin with the earliest incomplete milestone unless the user specifies another scope. Implement and run what is possible. If hardware is missing, continue with independent work and label hardware checks pending.
- Keep changes small enough to review. Preserve working features and avoid unrelated refactors. Record a meaningful design change and its tradeoff in docs/decisions.md.
- Distinguish measured results, assumptions and untested targets. Never mark a Windows, iPhone or meeting test passed on the strength of a mock.
- Do not install a root certificate, change OS trust, open firewall access or join a real meeting without the owner's informed authorization. Provide exact manual steps and rollback for changes that need the owner.
- If the request covers only one milestone, finish its tests and explain the next experiment. For a full build, continue through all feasible milestones.

## Proposed repository

| Path | Responsibility |
|---|---|
| README.md | Windows setup, startup, troubleshooting, trust removal and known limitations |
| pyproject.toml | Python package, dependency ranges, dev tools and test configuration |
| src/cambridge/__main__.py | CLI entry points, process lifecycle and graceful exit |
| src/cambridge/config.py | Validate selected adapter, port and certificate paths |
| src/cambridge/desktop.py | Local controls, QR, status and throttled preview |
| src/cambridge/server.py | HTTPS routes, validation and static phone assets |
| src/cambridge/session.py | One-use tickets, exclusive ownership, generation and expiry |
| src/cambridge/rtc.py | WebRTC negotiation, track consumption, recovery and teardown |
| src/cambridge/frames.py | Convert, letterbox, timestamp and replace latest frame |
| src/cambridge/output.py | Sole virtual camera writer and neutral slate |
| src/cambridge/web/ | Local HTML, CSS and JavaScript for Safari |
| tests/ | Unit tests, loopback peer tests and integration tests using fake output |
| docs/verification.md | PRD test IDs, versions, observations and outstanding device checks |

Use Python 3.12 x64 as an initial Windows compatibility target. Check actual wheels before pinning a tested dependency set. Start with NumPy, pyvirtualcam, pytest and a drawing library for the test clock. Add FastAPI, Uvicorn, aiortc, PyAV, QR generation and headless OpenCV as needed. Use vanilla browser JavaScript. Keep desktop, network and output dependencies separable so tests can run without a display or camera. Avoid unrelated infrastructure.

## Milestone 0 | Prove Windows can consume frames

**Start here on an empty checkout.** Create the package skeleton, setup instructions, ignore rules and a synthetic source. No phone, certificates or network required.

1. Generate a 1280×720 uint8 BGR frame with asymmetric color bars, readable left and right labels, elapsed time and a moving marker. A static image can hide a frozen pipeline.
2. Implement an injectable output interface with open, send and close. Use a fake sink for tests and lazy-load the Windows backend for real output.
3. Open pyvirtualcam with the OBS backend and BGR pixel format. Send at 30 FPS using a paced loop. Release the handle on Ctrl+C and exceptions. Never launch a competing OBS virtual camera producer.
4. Give distinct troubleshooting steps for missing backend and busy output where the backend can distinguish them. Otherwise report the uncertainty and list both checks.
5. Test size, channel order, visible change over time, pacing with a fake clock and cleanup on failure. Confirm the moving pattern in each meeting preview on Windows when available.

**First experiment** — Change only the producer rate to 5 FPS. Observe the marker becoming jumpy even if output still writes 30 times per second. Explain the difference between fresh frames and repeated writes.

## Milestone 1 | Prove phone capture

- Implement a preflight and HTTPS check page on one selected private address. Follow PRD section 6 for certificate setup and removal. Generate no private keys in the repository.
- Verify secure context and media API availability before asking for permission. Use a user gesture, video-only constraints and a muted playsinline preview.
- Add front/rear switching, Stop and permission recovery. Test denied access, unsupported constraints and page hide. Stop old tracks before reopening a lens where required.
- Verify the laptop receives zero media before Start. Record phone-specific results for T02 and T03.

## Milestone 2 | Establish one authenticated stream

- Implement the PRD section 5 endpoint contract before exposing any media route. Consume tickets atomically and compare session credentials securely. Use monotonic deadlines and one process for in-memory ownership.
- Generate a local QR containing a fragment ticket. Remove the fragment immediately. Never log request bodies, headers, SDP, candidates or raw ticket URLs.
- Configure empty ICE server lists explicitly on both peers. Use complete candidate gathering and finite timeouts. Accept a single incoming video track. Reject unauthorized offers before allocating peers.
- Capture a generation number in callbacks. Ignore late frames and close events from older peers. Avoid holding session locks while awaiting network operations.
- Run two local aiortc peers with a synthetic video track and fake sink. Prove that changing frames arrive. Separately check actual Safari negotiation and network isolation.

## Milestone 3 | Feed the real camera

- Run one asyncio network loop, a bounded conversion path and one paced output writer. Keep desktop widgets on the UI thread. Use safe handoffs across threads. Avoid unbounded task creation and queued preview updates.
- Convert each decoded image once to contiguous BGR. Fit the image proportionally into the fixed output canvas. Record dimensions and orientation before adding rotation logic. Mirror only local selfie preview.
- Use a replaceable latest-frame slot with generation, sequence number and monotonic receive time. A slow sink must skip obsolete frames. Clear the slot atomically on stop and recheck generation before publishing.
- Keep the virtual device open across lens changes and reconnects. Publish a neutral slate before first frame, after two seconds without input and immediately on local stop.
- Show capture FPS, output FPS, drops and frame age separately. Frame age on the laptop excludes time spent before arrival. Measure overall delay with the PRD timer experiment.

## Milestone 4 | Recover and shut down

Implement the state table in PRD section 5. Use a single retry owner on the phone and a server-side deadline. Handle loss, revoked credentials, stop during negotiation, rapid double taps, lock, page hide and adapter changes. A new peer must never revive a stopped session.

On stop, invalidate the generation, clear visible images, cancel retries and consumers, close the peer and stop phone tracks. On quit, also signal the writer, join workers with a timeout, close the camera and release the server port. Clean up on exceptions. Verify repeated startup and shutdown.

## Milestone 5 | Verify and distribute

Run T01–T12. Capture measured timings and failures in docs/verification.md. Include a clean Windows setup guide and a short first-call checklist. For a packaged build, include local web assets and required native libraries. Keep certificates and secrets external. Test the executable on Windows without an activated Python environment. OBS remains a separate prerequisite.

## Windows command contract

Implement these commands progressively and keep README examples synchronized. These are planned commands for the finished repository.

```powershell
py -3.12 -m venv .venv
.\.venv\Scripts\python.exe -m pip install -e ".[dev]"
.\.venv\Scripts\python.exe -m pytest -q
.\.venv\Scripts\python.exe -m cambridge pattern
.\.venv\Scripts\python.exe -m cambridge doctor
.\.venv\Scripts\python.exe -m cambridge run
```

The pattern command must work independently of HTTPS setup. The doctor command should report readiness without capturing video or changing system settings. The run command must fail with actionable guidance if trust material or the selected adapter is missing. Document configuration examples using placeholders.

## Minimum automated coverage

| Area | Required tests |
|---|---|
| Frame conversion | Known red and blue pixels, portrait, landscape, odd aspect ratio, non-contiguous arrays and empty input |
| Timing | No frame yet, exactly two seconds stale, slow sink, bounded slot and stop while a frame is in flight |
| Pairing | Expired, replayed and simultaneous claims, malicious origin, oversized offer and revoked session |
| Recovery | Late old-generation callback, stop during retry, deadline wins over offer timeout, explicit resume |
| Output | Fake sink counts, correct shape and dtype, busy backend, exception cleanup and repeat open |
| Transport | Loopback moving video, no audio, dropped peer and resource release |

Use deterministic fake clocks for deadline tests. Keep real network and hardware tests separately marked. Skip with an explicit reason when hardware is unavailable. Never include private meeting footage in fixtures.

## Handoff after each implementation task

Report what now runs, exact commands executed, test outcomes, any unverified device behavior and one next experiment. Include a short explanation of the engineering concept just demonstrated. For release evidence use this row format in docs/verification.md.

| Test ID | Date and environment | Expected | Observed | Result | Next action |
|---|---|---|---|---|---|
| T01 | Windows target pending | Moving clock in Teams and Zoom | No device test yet | Pending | Run pattern on Acer laptop |

Keep a failed result visible until a rerun provides new evidence.
