/* CamBridge phone shell — Milestone 2.
 *
 * Flow: QR fragment ticket -> POST /api/pair -> credential (memory only)
 *       -> Preview camera (getUserMedia, video only)
 *       -> Start streaming (RTCPeerConnection offer -> /api/offer -> answer)
 *       -> heartbeat every 3 s -> Stop (close pc, stop tracks, revoke)
 *
 * Rules enforced here:
 * - The ticket fragment is stripped via history.replaceState immediately.
 * - The credential lives only in this page's JS memory — never storage,
 *   never logs, never in the URL.
 * - Empty ICE server list: media stays on the LAN, no STUN/TURN.
 * - One peer at a time; a new offer increments `generation`.
 * - Page hide stops capture and requires an explicit tap to resume.
 */
"use strict";

const $ = (id) => document.getElementById(id);
const video = $("preview");
const statusPill = $("status");
const statusEl = $("status-text");
const errorEl = $("error");
const trackInfoEl = $("track-info");
const diagBox = $("diagnostics-box");
const diagList = $("diag-list");
const btnPreview = $("btn-preview");
const btnSwitch = $("btn-switch");
const btnStart = $("btn-start");
const btnStop = $("btn-stop");

/* ---------- state ---------- */

let credential = null;      // bearer token, memory only
let camStream = null;       // local getUserMedia stream (preview + sending)
let pc = null;              // RTCPeerConnection while streaming
let facing = "environment";
let generation = 0;
let heartbeatTimer = null;
let busy = false;
let paired = false;
let wantsStream = false;    // user's intent to stream (retry owner checks this)
let retryTimer = null;
let retryAttempt = 0;
let heartbeatFails = 0;

const ICE_SERVERS = [];     // explicit empty: LAN-only, no STUN/TURN
const HEARTBEAT_MS = 3000;
const RETRY_DELAYS_MS = [1000, 2000, 4000, 8000]; // PRD: 1,2,4,8 capped at 8
const HEARTBEAT_FAIL_LIMIT = 3;                  // ~10 s without contact

/* ---------- helpers ---------- */

function setStatus(text) {
  statusEl.textContent = text;
  statusPill.classList.toggle("live", /live to laptop/i.test(text));
  statusPill.classList.toggle(
    "warn", /retry|fail|lost|paused|unavailable|ended|stopped/i.test(text));
  statusPill.classList.toggle("err", /revoked|expired|not paired/i.test(text));
}

function showError(text) {
  errorEl.textContent = text;
  errorEl.hidden = false;
}
function clearError() { errorEl.hidden = true; errorEl.textContent = ""; }

async function api(path, { method = "GET", body, auth = false } = {}) {
  const headers = { "Content-Type": "application/json" };
  if (auth && credential) headers["Authorization"] = `Bearer ${credential}`;
  const resp = await fetch(path, {
    method, headers,
    body: body === undefined ? undefined : JSON.stringify(body),
    cache: "no-store",
  });
  let data = null;
  try { data = await resp.json(); } catch { /* non-JSON */ }
  if (!resp.ok) {
    const err = new Error((data && data.error) || `HTTP ${resp.status}`);
    err.status = resp.status;
    throw err;
  }
  return data;
}

function diag(label, ok, detail) {
  const li = document.createElement("li");
  li.className = ok ? "pass" : "fail";
  li.textContent = `${ok ? "PASS" : "FAIL"}  ${label}${detail ? " — " + detail : ""}`;
  diagList.appendChild(li);
  return ok;
}

function runDiagnostics() {
  diagBox.hidden = false;
  diag("Secure context (HTTPS)", window.isSecureContext, location.protocol);
  diag("mediaDevices.getUserMedia",
      !!(navigator.mediaDevices && navigator.mediaDevices.getUserMedia));
  diag("WebRTC supported", typeof RTCPeerConnection !== "undefined");
}

/* ---------- pairing ---------- */

async function tryPairFromFragment() {
  const hash = new URLSearchParams(location.hash.slice(1));
  const ticket = hash.get("ticket");
  if (!ticket) {
    setStatus("Scan the QR code on the laptop to pair.");
    return;
  }
  // Strip the ticket from the URL bar/history immediately (PRD §6).
  history.replaceState(null, "", location.pathname);
  setStatus("Pairing…");
  try {
    const res = await api("/api/pair", { method: "POST", body: { ticket } });
    credential = res.credential;
    paired = true;
    clearError();
    setStatus("Paired. Tap Preview camera, then Start streaming.");
    btnPreview.disabled = false;
    startHeartbeat();   // heartbeats run for the whole paired session
  } catch (err) {
    credential = null;
    paired = false;
    showError(`Pairing failed: ${err.message}. Ask for a fresh QR code.`);
    setStatus("Not paired.");
  }
}

/* ---------- camera ---------- */

function constraintsFor(mode) {
  return {
    audio: false,
    video: {
      facingMode: { ideal: mode },
      width: { ideal: 1280 },
      height: { ideal: 720 },
      frameRate: { ideal: 30 },
    },
  };
}

function cameraError(err) {
  const map = {
    NotAllowedError: "Camera permission denied — allow camera access for this page in Safari settings.",
    NotFoundError: "No camera found.",
    NotReadableError: "Camera busy in another app — close it and retry.",
    OverconstrainedError: "Requested settings unsupported.",
    SecurityError: "Camera blocked: page is not a secure context.",
  };
  return map[err && err.name] || `Camera error: ${err && err.name || err}`;
}

function describeTrack() {
  if (!camStream) { trackInfoEl.textContent = "No camera active."; return; }
  const t = camStream.getVideoTracks()[0];
  const s = t ? t.getSettings() : {};
  trackInfoEl.textContent =
    `${(t && t.label) || "camera"} — ${s.width}x${s.height} @ ${s.frameRate || "?"}fps` +
    ` (${facing === "user" ? "front" : "rear"})`;
}

async function ensureCamera() {
  if (camStream) return;
  camStream = await navigator.mediaDevices.getUserMedia(constraintsFor(facing));
  video.srcObject = camStream;
  describeTrack();
}

async function onPreview() {
  if (busy) return;
  busy = true; clearError();
  try {
    await ensureCamera();
    setStatus("Previewing — video stays on this phone until Start.");
    btnSwitch.disabled = false;
    btnStart.disabled = false;
    btnPreview.disabled = true;
  } catch (err) {
    showError(cameraError(err));
    setStatus("Camera unavailable.");
  } finally { busy = false; }
}

async function onSwitch() {
  if (busy || !camStream) return;
  busy = true; clearError();
  const previous = facing;
  facing = facing === "environment" ? "user" : "environment";
  try {
    // Acquire the new lens BEFORE touching the old stream, so a failure
    // leaves the current camera (and any live send) untouched.
    const next = await navigator.mediaDevices.getUserMedia(constraintsFor(facing));
    const nextTrack = next.getVideoTracks()[0];

    // If streaming, swap the sender's source track — replaceTrack needs no
    // renegotiation; the m-line and generation stay the same.
    if (pc) {
      const sender = pc.getSenders()
        .find((s) => s.track && s.track.kind === "video");
      if (sender) await sender.replaceTrack(nextTrack);
    }

    // Only now retire the old camera: preview + any sender reference moved.
    camStream.getTracks().forEach((t) => t.stop());
    camStream = next;
    video.srcObject = next;
    describeTrack();
    setStatus(pc ? "Live to laptop — lens switched."
                : "Previewing — video stays on this phone until Start.");
  } catch (err) {
    facing = previous;  // restore lens choice on failure
    showError(cameraError(err));
    setStatus("Lens switch failed — tap Switch to retry.");
  } finally { busy = false; }
}

/* ---------- streaming ---------- */

function waitIceComplete(targetPc, timeoutMs = 8000) {
  if (targetPc.iceGatheringState === "complete") return Promise.resolve();
  return new Promise((resolve, reject) => {
    const timer = setTimeout(
      () => reject(new Error("ICE gathering timed out")), timeoutMs);
    targetPc.addEventListener("icegatheringstatechange", () => {
      if (targetPc.iceGatheringState === "complete") {
        clearTimeout(timer); resolve();
      }
    });
  });
}

function onConnState() {
  if (!pc) return;
  const st = pc.connectionState;
  if (st === "connected") {
    retryAttempt = 0;  // PRD: first successful (re)connect resets backoff
    setStatus("Live to laptop — meeting apps see OBS Virtual Camera.");
    btnStart.disabled = true;
    btnStop.disabled = false;
  } else if (["failed", "disconnected", "closed"].includes(st)) {
    const dead = pc;
    pc = null;
    dead.close().catch(() => {});
    if (wantsStream && paired && camStream) {
      scheduleRetry(st);
    } else {
      setStatus("Connection ended.");
      btnStart.disabled = !paired;
      btnStop.disabled = true;
    }
  }
}

async function connectPeer() {
  generation += 1;
  const next = new RTCPeerConnection({ iceServers: ICE_SERVERS });
  next.onconnectionstatechange = onConnState;
  for (const track of camStream.getVideoTracks()) {
    next.addTrack(track, camStream);
  }
  pc = next;
  try {
    const offer = await next.createOffer();
    await next.setLocalDescription(offer);
    await waitIceComplete(next);
    const res = await api("/api/offer", {
      method: "POST", auth: true,
      body: { generation, type: "offer", sdp: next.localDescription.sdp },
    });
    await next.setRemoteDescription({ type: res.type, sdp: res.sdp });
  } catch (err) {
    const dead = pc;
    pc = null;
    if (dead) dead.close().catch(() => {});
    throw err;
  }
}

function scheduleRetry(reason) {
  const delay = RETRY_DELAYS_MS[Math.min(retryAttempt, RETRY_DELAYS_MS.length - 1)];
  retryAttempt += 1;
  setStatus(`Connection ${reason} — retrying in ${delay / 1000}s…`);
  clearTimeout(retryTimer);
  retryTimer = setTimeout(async () => {
    retryTimer = null;
    if (!wantsStream || !paired || !camStream || pc) return;
    try {
      await connectPeer();
    } catch (err) {
      if (err.status === 401 || err.status === 403) {
        endSession("Session revoked — scan a fresh QR code.");
      } else {
        scheduleRetry("failed");
      }
    }
  }, delay);
}

function clearRetry() {
  clearTimeout(retryTimer);
  retryTimer = null;
  retryAttempt = 0;
}

async function onStart() {
  if (busy || !paired || pc) return;
  busy = true; clearError();
  wantsStream = true;
  setStatus("Connecting…");
  try {
    await ensureCamera();
    await connectPeer();
    btnStart.disabled = true;
    btnStop.disabled = false;
  } catch (err) {
    wantsStream = false;
    if (err.status === 401 || err.status === 403) {
      endSession("Session expired — scan a fresh QR code.");
    } else {
      showError(`Start failed: ${err.message}`);
      setStatus("Connection failed — tap Start to retry.");
      btnStart.disabled = false;
    }
  } finally { busy = false; }
}

function endSession(message) {
  wantsStream = false;
  clearRetry();
  stopHeartbeat();
  teardownPeer();
  paired = false; credential = null;
  showError(message);
  setStatus("Not paired.");
  btnPreview.disabled = true; btnSwitch.disabled = true;
  btnStart.disabled = true; btnStop.disabled = true;
}

function suspendForResume() {
  // ~10 s without laptop contact: stop capture, require an explicit tap.
  wantsStream = false;
  clearRetry();
  teardownPeer();
  stopCamera();
  setStatus("Lost contact with laptop — tap Preview camera to resume.");
  btnPreview.disabled = false; btnSwitch.disabled = false;
  btnStart.disabled = !paired; btnStop.disabled = true;
}

function startHeartbeat() {
  stopHeartbeat();
  heartbeatFails = 0;
  heartbeatTimer = setInterval(async () => {
    try {
      await api("/api/heartbeat", { method: "POST", auth: true, body: {} });
      heartbeatFails = 0;
    } catch (err) {
      if (err.status === 401 || err.status === 403) {
        endSession("Session revoked — scan a fresh QR code.");
        return;
      }
      heartbeatFails += 1;
      if (heartbeatFails >= HEARTBEAT_FAIL_LIMIT) suspendForResume();
    }
  }, HEARTBEAT_MS);
}

function stopHeartbeat() {
  if (heartbeatTimer) { clearInterval(heartbeatTimer); heartbeatTimer = null; }
}

async function teardownPeer() {
  const dead = pc;
  pc = null;             // detach first so onConnState doesn't schedule retry
  if (dead) {
    try { await dead.close(); } catch {}
  }
  btnStart.disabled = !paired;
  btnStop.disabled = true;
}

async function onStop() {
  if (busy) return;
  busy = true;
  wantsStream = false;
  clearRetry();
  try {
    if (credential) {
      try { await api("/api/stop", { method: "POST", auth: true, body: {} }); }
      catch { /* server may already be gone */ }
    }
  } finally {
    await teardownPeer();
    stopCamera();
    stopHeartbeat();
    credential = null; paired = false;
    clearError();
    setStatus("Stopped. Scan the QR code on the laptop to pair again.");
    btnPreview.disabled = true; btnSwitch.disabled = true;
    btnStart.disabled = true;
    busy = false;
  }
}

function stopCamera() {
  if (camStream) {
    camStream.getTracks().forEach((t) => t.stop());
    camStream = null;
  }
  video.srcObject = null;
  describeTrack();
}

/* ---------- wiring ---------- */

btnPreview.addEventListener("click", onPreview);
btnSwitch.addEventListener("click", onSwitch);
btnStart.addEventListener("click", onStart);
btnStop.addEventListener("click", onStop);

document.addEventListener("visibilitychange", () => {
  if (document.hidden && (camStream || pc)) {
    // Safari suspends capture in background — stop explicitly and suspend
    // retries; resume on return requires a user gesture (PRD §5).
    wantsStream = false;
    clearRetry();
    teardownPeer();
    stopCamera();
    setStatus("Paused while hidden. Tap Preview camera to resume.");
    btnPreview.disabled = false; btnSwitch.disabled = false;
    btnStart.disabled = !paired; btnStop.disabled = true;
  }
});

window.addEventListener("pagehide", () => {
  stopHeartbeat();
  if (pc) { try { pc.close(); } catch {} pc = null; }
  stopCamera();
});

runDiagnostics();
tryPairFromFragment();
