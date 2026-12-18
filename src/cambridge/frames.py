"""Frame conversion and the latest-frame slot.

Pipeline position: aiortc delivers ``av.VideoFrame`` objects here; we convert
each decoded image ONCE to a contiguous uint8 BGR array fitted into the fixed
1280x720 canvas (aspect preserved, centered padding — PRD F06), then publish
it into a single replaceable slot. The output loop reads the slot at 30 FPS
and sends whatever is freshest — or the neutral slate when input is stale.

Why a slot instead of a queue: video is a *latest-wins* stream. A queue would
build latency under load; a slot bounds memory to exactly one frame and a slow
consumer naturally skips obsolete frames (drops are counted, not hidden).
"""

from __future__ import annotations

import threading
import time
from dataclasses import dataclass

import av
import numpy as np
from PIL import Image, ImageDraw, ImageFont

from .pattern import HEIGHT, WIDTH, _load_font

# A frame older than this is treated as absent -> neutral slate (PRD F07).
STALE_AFTER_S = 2.0


def letterbox_bgr(rgb: np.ndarray, out_w: int = WIDTH,
                  out_h: int = HEIGHT) -> np.ndarray:
    """Fit an RGB uint8 image into the canvas preserving aspect ratio.

    Returns contiguous BGR (out_h, out_w, 3) with centered black padding.
    """
    if rgb.size == 0 or rgb.ndim != 3 or rgb.shape[2] != 3:
        raise ValueError(f"expected HxWx3 RGB image, got {rgb.shape}")
    h, w = rgb.shape[:2]
    scale = min(out_w / w, out_h / h)
    nw, nh = max(1, round(w * scale)), max(1, round(h * scale))

    img = Image.fromarray(rgb, "RGB").resize((nw, nh), Image.Resampling.BILINEAR)
    canvas = Image.new("RGB", (out_w, out_h), (16, 16, 20))
    canvas.paste(img, ((out_w - nw) // 2, (out_h - nh) // 2))
    bgr = np.asarray(canvas)[:, :, ::-1]
    return np.ascontiguousarray(bgr)


def video_frame_to_bgr(frame: av.VideoFrame,
                       out_w: int = WIDTH,
                       out_h: int = HEIGHT) -> np.ndarray:
    """Convert one decoded av.VideoFrame to canvas-fitted contiguous BGR.

    ``reformat`` handles whatever pixel format the decoder produced
    (yuv420p, nv12, rgb24, ...) — we always ask for rgb24 once, here, so the
    hot path downstream never sees YUV.
    """
    rgb_frame = frame if frame.format.name == "rgb24" else frame.reformat(
        format="rgb24")
    rgb = rgb_frame.to_ndarray()  # HxWx3 uint8 RGB
    # Drop alpha if a format snuck through with 4 channels.
    if rgb.ndim == 3 and rgb.shape[2] == 4:
        rgb = rgb[:, :, :3]
    if not rgb.flags["C_CONTIGUOUS"]:
        rgb = np.ascontiguousarray(rgb)
    return letterbox_bgr(rgb, out_w, out_h)


def make_slate(text: str = "CamBridge — waiting for phone",
               width: int = WIDTH, height: int = HEIGHT) -> np.ndarray:
    """Neutral slate published before first frame, on stale input, on stop."""
    img = Image.new("RGB", (width, height), (16, 16, 20))
    draw = ImageDraw.Draw(img)
    font = _load_font(48)
    bbox = draw.textbbox((0, 0), text, font=font)
    tw, th = bbox[2] - bbox[0], bbox[3] - bbox[1]
    draw.text(((width - tw) / 2, (height - th) / 2), text,
              font=font, fill=(120, 130, 140))
    bgr = np.asarray(img)[:, :, ::-1]
    return np.ascontiguousarray(bgr)


@dataclass
class FrameRecord:
    bgr: np.ndarray
    generation: int
    seq: int
    received_mono: float


class LatestFrameSlot:
    """Single replaceable slot keyed by an exact generation.

    ``begin(gen)`` arms the slot for one peer generation; ``put`` accepts only
    frames carrying that exact generation, so a frame in flight from a
    superseded peer can never be published after ``clear()``/``begin()``.
    ``get`` returns the record only while fresh — latest-wins, bounded to one
    frame, slow consumers skip obsolete frames instead of queueing them.
    """

    def __init__(self, stale_after: float = STALE_AFTER_S) -> None:
        self._lock = threading.Lock()
        self._active_generation: int | None = None
        self._record: FrameRecord | None = None
        self._seq = 0
        self.dropped = 0  # puts that replaced an unconsumed fresh frame
        self.rejected = 0  # puts refused (wrong generation / disarmed)
        self._stale_after = stale_after

    def begin(self, generation: int) -> None:
        """Arm the slot for a new peer generation (atomic recheck point)."""
        with self._lock:
            self._active_generation = generation
            self._record = None
            self._seq = 0

    def clear(self) -> None:
        """Disarm: every subsequent put is rejected until begin() is called."""
        with self._lock:
            self._active_generation = None
            self._record = None

    def put(self, bgr: np.ndarray, generation: int,
            now: float | None = None) -> bool:
        """Publish a frame iff ``generation`` is the armed one."""
        now = time.monotonic() if now is None else now
        with self._lock:
            if generation != self._active_generation:
                self.rejected += 1
                return False
            if self._record is not None:
                self.dropped += 1
            self._seq += 1
            self._record = FrameRecord(bgr=bgr, generation=generation,
                                       seq=self._seq, received_mono=now)
            return True

    def get(self, now: float | None = None) -> FrameRecord | None:
        """Return the record only if fresh; None when empty, disarmed or stale."""
        now = time.monotonic() if now is None else now
        with self._lock:
            r = self._record
            if r is None or self._active_generation is None:
                return None
            if now - r.received_mono > self._stale_after:
                return None
            return r
