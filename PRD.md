# CamBridge | Product requirements

**Draft 0.1 · 18 December 2026 · Owner and first tester — Rajat Pradhan**

## 1. The job to be done

When Rajat joins a Teams or Zoom meeting on his Acer Nitro V 15, he wants to mount his iPhone 11 near the screen, check the framing on his laptop and use the phone's camera for the entire call. He keeps the meeting, screen sharing and headset audio on Windows. He can stop sharing from either device and tell when the phone is transmitting.

**First release decision** — Build a personal, video-only utility for one iPhone and one Windows laptop on a trusted private Wi-Fi network. Use Safari for capture, Python for transport and processing, and the existing OBS Virtual Camera for Windows output. The name in the meeting app will be **OBS Virtual Camera**. CamBridge owns the feed. A separately named Windows camera would require additional integration.

**Release question** — Can Rajat start a second meeting without touching certificate settings, stay connected for an hour and recover from a brief Wi-Fi interruption without rejoining the meeting?

All numbers below are proposed targets. No device tests have run. Record actual versions of Windows, iOS, OBS, Python, Teams and Zoom in each release report.

## 2. Scope and priorities

| Priority | Deliverable | Evidence |
|---|---|---|
| P0 | Private HTTPS setup, QR pairing and explicit camera consent | Fresh-device walkthrough and repeat start |
| P0 | Rear camera by default, front switch, correct orientation and laptop preview | Readable printed text and a face in both orientations |
| P0 | Continuous fixed-size Windows camera output and independent audio | Remote participant sees motion in Teams and Zoom separately |
| P0 | Stop, safe placeholder, reconnect and cleanup | Interruption and privacy tests in section 8 |
| P0 | Local diagnostics, reproducible developer launch and setup guide | Second launch from a clean checkout |
| P1 | Lower bandwidth capture preset, wake lock when supported, packaged Windows launcher | Verify on the target laptop after P0 passes |
| Later | USB, native iOS capture, custom Windows camera name, audio routing, 1080p, effects and multiple phones | Separate decisions after reliability measurements |

No account, subscription, cloud relay, analytics, recording or automatic meeting join. The webcam link should work without internet after setup. Teams and Zoom meetings still need their own connectivity. Locked-screen or background capture is outside the Safari MVP.

## 3. User experience

### First launch

1. Run the Windows preflight. Show the selected private IPv4 address, HTTPS port, certificate status and output device. Let the user choose another adapter if VPN, Ethernet or virtual adapters appear. Never silently select a public interface.
2. Run a moving test pattern with a clock and color bars. In Teams under Settings → Devices and Zoom under Settings → Video & effects, choose OBS Virtual Camera. Check motion in each preview separately. Keep the headset or laptop microphone selected.
3. Set up trusted HTTPS for the displayed address using section 6. Explain the trust implications before changing the phone. Offer a check page that reports secure context and camera API availability without requesting a camera.
4. Place the phone horizontally at eye level, connect power if needed and enable Focus if desired. Keep Safari visible and the phone unlocked. Use a private network that allows devices to communicate.

### Every meeting

1. Click **Pair phone**. The laptop shows a QR, its expiry countdown, the selected network address and a regenerate button. Replace any expired QR. Hide the QR after successful pairing.
2. Scan with the iPhone camera and open in Safari. The page explains which laptop receives video. Tap **Preview camera** and grant camera access. A muted inline preview appears. No frames leave the phone at this point.
3. Tap **Start streaming**. The laptop switches from its neutral waiting screen to a live preview after the first decoded frame. The phone shows **Live to laptop**, the active lens and a prominent **Stop** button. Explain that meeting software controls who sees the webcam.
4. Confirm framing on the laptop. Select OBS Virtual Camera in the meeting. Switching lenses keeps the Windows device open. Mirror only the front-facing self-preview. Preserve the original outgoing image so printed words remain readable.
5. Tap **Stop** on either device. Clear live images, stop camera tracks, revoke pairing and show a neutral frame. **Quit** on Windows also releases the camera backend and HTTPS listener.

### Screen requirements

| Surface | Required controls and feedback |
|---|---|
| Windows, waiting | Adapter, trust check, output test, QR, expiry, regenerate and quit |
| Windows, live | Preview, received dimensions, fresh input FPS, output FPS, frame age, dropped-frame count, stop and quit |
| Phone | Large inline preview, lens switch, preview/start/stop, readable status, foreground reminder and retry |
| Interrupted | Explain the cause when known, show retry progress, offer stop and fresh pairing |

Use text alongside color. Make phone controls at least 44 CSS pixels tall. Keep Stop visible in portrait and landscape. Display actionable errors without raw exception dumps.

## 4. Functional contract

| ID | Required behavior | Acceptance check |
|---|---|---|
| F01 | Preflight distinguishes missing OBS components, busy camera, port conflict and invalid certificate | Each simulated fault has a distinct recovery message |
| F02 | A single-use QR grants one phone a session. Regeneration invalidates previous unused codes | Expired, replayed and competing claims cannot replace a live sender |
| F03 | Ask only for video after a user gesture. Support denial and retry | No microphone prompt or audio track. Denial leaves the page usable |
| F04 | Prefer rear 1280×720 at 30 FPS. Accept negotiated alternatives and show actual values | A lower-resolution input still fills the output canvas proportionally with padding |
| F05 | Switching lens stops the previous capture before reacquisition where required | Ten switches leave one active track. On failure restore the old lens or offer retry |
| F06 | Output remains 1280×720 at a nominal 30 FPS across rotation, resizing and reconnect | No stretched faces, inverted text or device reselection |
| F07 | A silent input becomes a neutral slate within two seconds of the last received frame | The last face never remains indefinitely on the feed |
| F08 | Retry transient loss only while the user still intends to stream | Stop, expiry or replacement prevents stale retries from restoring video |
| F09 | Keep the phone camera and network use visible to the user | Local preview and transmitting have distinct states. Stop releases capture |
| F10 | Avoid persistent media and secret retention | No frames, credentials, QR payloads or session descriptions appear in logs or storage |

## 5. Engineering design

### Data flow

Safari captures one video track with getUserMedia. HTTPS carries pairing and WebRTC negotiation messages. WebRTC carries encrypted real-time video directly over the LAN. Python receives decoded frames through aiortc and PyAV. A conversion worker fits each image into a fixed canvas. A separate output loop sends the newest frame through pyvirtualcam. Teams or Zoom reads OBS Virtual Camera.

The local desktop interface owns pairing and stop controls. Use a small native window such as Tkinter with a throttled preview. Keep administrative actions outside the phone-facing API. Bundle all browser assets locally.

### Proposed session protocol

| Operation | Contract |
|---|---|
| GET / | Return the phone shell with no third-party assets. A URL fragment carries a random one-use ticket |
| POST /api/pair | Exchange ticket in JSON for an opaque in-memory bearer credential. Atomically consume the ticket. Return session lifetime and display name |
| POST /api/offer | Authenticated JSON containing generation, type and SDP. Return the matching answer and generation after candidate gathering |
| POST /api/heartbeat | Authenticated every three seconds while paired. Return intent and current generation. A revoked session stops the sender |
| POST /api/stop | Authenticated and idempotent for the current session. Close peer, invalidate credentials and clear buffers |

Use one complete offer and answer per connection attempt. Wait for ICE gathering to complete before sending each description. Set explicit empty ICE server lists on both peers. Verify local candidate resolution on the actual iPhone, including mDNS names. Do not add an external discovery server as a silent fallback. Prefer automatic negotiation of a mutually supported video codec. Record the result. Reject extra tracks, malformed requests and stale generations. Bound body sizes and negotiation time.

### State and recovery

| Event | Action | Next state |
|---|---|---|
| Output ready | Publish neutral slate | Waiting |
| Ticket claimed | Reserve sender for up to 90 seconds before first offer | Paired |
| Start pressed | Create peer and negotiate, allow 12 seconds per attempt | Connecting |
| First fresh decoded frame | Replace slate, reset retry count | Live |
| No new frame for two seconds | Discard cached image and publish slate | Interrupted |
| Transport resumes | Accept only fresh frames from current generation | Live |
| Peer fails or remains stalled for five seconds | Close old peer and renegotiate with delays of 1, 2, 4 then 8 seconds, capped at 8 | Reconnecting |
| 30 seconds since loss without recovery | Revoke session and require a new scan | Waiting |
| User stops | Cancel retries, invalidate generation, flush frames and stop capture | Waiting |
| Quit | Stop all tasks and release resources | Closed |

The recovery deadline overrides individual attempt timers. A phone that misses heartbeats for 10 seconds stops local capture and requires an explicit resume gesture on return. If Safari is suspended, recheck authorization before resuming. On page hide, stop capture and suspend retries. A foreground return requires a user gesture and a valid session or a fresh scan. When reachable, a desktop stop closes the peer immediately and the phone confirms revocation by the next heartbeat. A disconnected laptop cannot guarantee instant remote hardware shutdown.

### Frame handling

Use a single replaceable latest-frame slot between stages. Decode continuously and drop obsolete frames under load. Preserve aspect ratio with centered padding. Validate orientation using real frames before applying any rotation. Use contiguous uint8 BGR arrays with shape (720, 1280, 3) and explicitly select the matching output format. Reuse the latest fresh frame only until the stale timeout. Use monotonic time for deadlines. Rate-limit desktop preview independently to about 10 FPS. No blocking camera writes on the asyncio event loop.

## 6. Privacy, setup and network boundaries

Safari needs a secure context. A plain HTTP page on the laptop's LAN address is insufficient. A QR alone cannot establish certificate trust.

**Proposed developer setup** — Use a dedicated local development CA, such as one created with mkcert in an isolated CA directory. Issue a server certificate whose subject alternative names cover the selected private IP. Keep the CA signing key private and preferably offline after issuance. Store the server key outside the repository with access limited to the local user. The application needs only its server key and certificate.

Transfer only the public root certificate through a trusted channel and verify its fingerprint against the laptop before installation. Explain that a trusted root can authorize other sites too. Only proceed on a personally controlled phone with informed consent. Install the profile and enable SSL trust under Settings → General → About → Certificate Trust Settings. Confirm Safari loads the exact HTTPS address without warnings. Document profile removal under Settings → General → VPN & Device Management and removal of any desktop trust added during setup. Never offer a certificate-warning bypass. If a local root is unacceptable, evaluate an existing trusted domain with private DNS or revisit native capture.

Prefer a stable DHCP reservation. After an address change, recheck certificate coverage and regenerate the QR. Bind HTTPS to the chosen private interface, default TCP 8443. WebRTC also needs local media connectivity, typically dynamic UDP ports. Restrict Windows firewall access to the application on the private profile and local subnet. Verify the chosen ICE path stays on the intended LAN even with a VPN present. No port forwarding or public tunnels.

Generate tickets with at least 128 bits of randomness and a 60-second lifetime. Clear the fragment with history replacement immediately after reading. Keep credentials in memory only, expire sessions after four hours and warn before expiry. Check Host and Origin, require JSON and authorization on protected endpoints, disable cross-origin access, use no-store and no-referrer, and rate-limit pairing failures. A QR is a secret. Never show it during screen sharing.

## 7. Performance goals

| Measure | Proposed target | Method |
|---|---|---|
| Repeat setup | ≤30 seconds in 4 of 5 trials | Pair phone click to first moving laptop preview after trust setup |
| Fresh frames | ≥24 FPS average in good light on stable Wi-Fi at 720p | Count unique incoming frames over five minutes, excluding duplicates |
| Local video delay | Median ≤300 ms and 95th percentile ≤500 ms | Point phone at millisecond timer and compare with local output preview in 30 simultaneous observations |
| Recovery | Live within 15 seconds after a five-second Wi-Fi interruption | Three trials with Safari foregrounded and network restored |
| Endurance | One hour per meeting app without manual restart | Record disconnects, CPU, memory, FPS, temperature warnings and user-visible faults |
| Memory | No sustained growth after warm-up | Compare five-minute median working sets near minute 10 and minute 60. Investigate growth above 100 MB |

The meeting provider may change resolution and introduce extra delay. Report remote observations separately. If 720p proves unstable, try 640×360 capture at 24 FPS while preserving fixed output dimensions. Report the reduced quality explicitly.

## 8. Release verification

| Test | Procedure | Pass condition |
|---|---|---|
| T01 | Run moving bars on Windows, then open both meeting previews separately | Correct colors, timer advances, output closes and reopens |
| T02 | Install trust on iPhone, open check page, change to an uncovered IP | Valid address works. Wrong address fails visibly before capture |
| T03 | Deny permission, retry, preview, then start | No transmission before Start. Only one video track after consent |
| T04 | Race two claims, replay a ticket, retry after expiry and send a stale offer | Exactly one authorized owner and no stream takeover |
| T05 | Show printed text, rotate phone and switch lenses ten times | Natural proportions, correct orientation and readable outgoing text |
| T06 | Cut Wi-Fi for five seconds, then repeat for over 30 seconds | Slate by two seconds, short outage recovers, long outage requires a scan |
| T07 | Stop from both ends separately during live video and retry | Output clears immediately on desktop stop or within stale limit on lost signal. No automatic restart |
| T08 | Lock phone, switch apps, return, then quit desktop | No hidden restart. Resume is explicit. Relaunch can acquire camera and port |
| T09 | Disconnect router WAN while keeping LAN active | Pairing and local moving output work without external services |
| T10 | Join real Teams and Zoom test calls separately for 60 minutes each | A second participant confirms motion and headset audio. Record section 7 metrics |
| T11 | Simulate slow conversion, missing OBS, busy camera and isolated guest Wi-Fi | Bounded memory, useful error and documented recovery |
| T12 | Inspect logs, browser storage, outbound connections and project files | No retained media, credential leaks or unexpected external services |

Release requires evidence for each P0 requirement. Record failed cases, configuration and reproducible steps. A passing simulated test cannot establish hardware compatibility.

## 9. Delivery sequence and open decisions

1. Prove Windows output with a synthetic clock before touching networking.
2. Prove trusted iPhone capture and lens switching without transmitting.
3. Prove LAN negotiation and decode one moving feed. Measure fresh FPS.
4. Connect the two working paths, then add pairing UI, interruption handling and cleanup.
5. Run the release matrix. Package only after the Python launch path is reproducible.

Open decisions depend on measurements. Can Safari and aiortc resolve candidates on Rajat's router? Does the installed OBS backend work in both meeting clients under their current policies? Does the phone remain cool for an hour? Is installing a private CA acceptable for daily use? Record the answer and evidence before broadening scope.

## 10. Implementation references

- [Browser camera access and secure contexts](https://developer.mozilla.org/en-US/docs/Web/API/MediaDevices/getUserMedia)
- [Apple certificate trust settings](https://support.apple.com/en-us/102390)
- [mkcert setup and private-key precautions](https://github.com/FiloSottile/mkcert)
- [aiortc peer and media APIs](https://aiortc.readthedocs.io/en/latest/api.html)
- [pyvirtualcam Windows backend and examples](https://github.com/letmaik/pyvirtualcam)
- [OBS Studio downloads](https://obsproject.com/download)
- [Teams device settings](https://support.microsoft.com/en-us/teams/notifications-settings/manage-your-device-settings-in-microsoft-teams)
- [Zoom desktop settings](https://support.zoom.com/hc/en/article?id=zm_kb&sysparm_article=KB0060612)
