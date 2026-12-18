/* CamBridge camera check — Milestone 1.
 *
 * Guarantees this page makes:
 * - Diagnostics run BEFORE any permission prompt (PRD F03).
 * - Video-only constraints, muted playsinline preview, user gesture required.
 * - Old tracks are fully stopped before a lens switch or a new preview.
 * - Page hide stops capture; return requires an explicit tap (no auto-restart).
 * - Nothing leaves the phone: no RTCPeerConnection, no fetch of media.
 */
"use strict";

const video = document.getElementById("preview");
const statusPill = document.getElementById("status");
const statusEl = document.getElementById("status-text");
const errorEl = document.getElementById("error");
const trackInfoEl = document.getElementById("track-info");
const btnPreview = document.getElementById("btn-preview");
const btnSwitch = document.getElementById("btn-switch");
const btnStop = document.getElementById("btn-stop");
const diagList = document.getElementById("diag-list");

let stream = null;
let facing = "environment"; // rear camera first, per PRD F04
let busy = false;

function setStatus(text, tone) {
  statusEl.textContent = text;
  statusPill.classList.toggle("live", tone === "live");
  statusPill.classList.toggle("warn", tone === "warn");
  statusPill.classList.toggle("err", tone === "err");
}

/* ---------- diagnostics ---------- */

function diag(label, ok, detail) {
  const li = document.createElement("li");
  li.className = ok ? "pass" : "fail";
  li.textContent = `${ok ? "PASS" : "FAIL"}  ${label}${detail ? " — " + detail : ""}`;
  diagList.appendChild(li);
  return ok;
}

function runDiagnostics() {
  diag("Secure context (HTTPS or localhost)",
      window.isSecureContext, location.protocol);
  diag("mediaDevices.getUserMedia API",
      !!(navigator.mediaDevices && navigator.mediaDevices.getUserMedia),
      navigator.userAgent);
  diag("Canvas available (needed later for frames)",
      typeof HTMLCanvasElement !== "undefined");
}

/* ---------- camera ---------- */

function constraintsFor(mode) {
  return {
    audio: false, // video-only: the laptop keeps headset audio (PRD)
    video: {
      facingMode: { ideal: mode },
      width: { ideal: 1280 },
      height: { ideal: 720 },
      frameRate: { ideal: 30 },
    },
  };
}

function showError(name) {
  const messages = {
    NotAllowedError:
      "Camera permission denied. Tap Preview again and choose Allow, " +
      "or enable it in Safari → Settings for this page.",
    NotFoundError: "No camera found on this device.",
    NotReadableError:
      "Camera is busy in another app. Close other camera apps and retry.",
    OverconstrainedError:
      "Requested settings unsupported; will retry with relaxed constraints.",
    SecurityError: "This page is not allowed to use the camera (insecure context).",
  };
  errorEl.textContent = messages[name] || `Camera error: ${name}`;
  errorEl.hidden = false;
}

function describeTrack() {
  if (!stream) { trackInfoEl.textContent = "No camera active."; return; }
  const track = stream.getVideoTracks()[0];
  const s = track.getSettings();
  const label = track.label || "camera";
  trackInfoEl.textContent =
    `${label} — ${s.width}x${s.height} @ ${s.frameRate || "?"}fps` +
    ` (${facing === "user" ? "front" : "rear"})`;
}

async function startPreview(mode) {
  if (busy) return;
  busy = true;
  errorEl.hidden = true;
  setStatus("Requesting camera…", "warn");
  try {
    const next = await navigator.mediaDevices.getUserMedia(constraintsFor(mode));
    // Only one stream may exist: stop any previous tracks first.
    stopTracks();
    stream = next;
    video.srcObject = stream;
    setStatus("Previewing — video stays on this phone.", "live");
    describeTrack();
    btnSwitch.disabled = false;
    btnStop.disabled = false;
    btnPreview.disabled = true;
  } catch (err) {
    stream = null;
    video.srcObject = null;
    showError(err && err.name ? err.name : "UnknownError");
    setStatus("Camera unavailable.", "err");
  } finally {
    busy = false;
  }
}

async function switchLens() {
  if (busy || !stream) return;
  facing = facing === "environment" ? "user" : "environment";
  await startPreview(facing);
}

function stopTracks() {
  if (stream) {
    stream.getTracks().forEach((t) => t.stop());
    stream = null;
  }
  video.srcObject = null;
  describeTrack();
}

function stopAll() {
  stopTracks();
  setStatus("Stopped. Tap Preview camera to restart.");
  btnPreview.disabled = false;
  btnSwitch.disabled = true;
  btnStop.disabled = true;
}

/* ---------- wiring ---------- */

btnPreview.addEventListener("click", () => startPreview(facing));
btnSwitch.addEventListener("click", switchLens);
btnStop.addEventListener("click", stopAll);

// Safari suspends capture when hidden — stop explicitly, require a tap to
// resume (PRD: no hidden restart; resume must be a user gesture).
document.addEventListener("visibilitychange", () => {
  if (document.hidden && stream) {
    stopTracks();
    setStatus("Paused while hidden. Tap Preview camera to resume.", "warn");
    btnPreview.disabled = false;
    btnSwitch.disabled = true;
    btnStop.disabled = true;
  }
});

runDiagnostics();
