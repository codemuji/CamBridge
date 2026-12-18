"""Paced frame production: generate -> send at a fixed rate.

Pacing rule: the loop sleeps until each frame's *deadline*, not for a fixed
amount after sending. If rendering takes longer than a frame period, the next
deadline is already past and the loop sends immediately — it never bursts to
"catch up" more than one frame, because ``next_deadline`` only advances once
per iteration. This is a simple deadline scheduler, the same idea an OS uses
for periodic timers.

``clock`` is injectable: tests pass a fake that records sleeps instead of
blocking, which makes pacing deterministic.
"""

from __future__ import annotations

import threading
import time
from dataclasses import dataclass
from typing import Callable, Protocol

import numpy as np

from .frames import LatestFrameSlot, make_slate
from .output import FrameSink
from .pattern import PatternSource


class Clock(Protocol):
    def now(self) -> float: ...
    def sleep(self, seconds: float) -> None: ...


class SystemClock:
    def now(self) -> float:
        return time.monotonic()

    def sleep(self, seconds: float) -> None:
        time.sleep(seconds)


def stream_pattern(
    sink: FrameSink,
    fps: float = 30.0,
    *,
    max_frames: int | None = None,
    stop_event: threading.Event | None = None,
    clock: Clock | None = None,
    pattern: PatternSource | None = None,
) -> int:
    """Send pattern frames to ``sink`` until stopped. Returns frames sent.

    The sink must already be open; this function owns ``close()`` and runs it
    in ``finally`` so the camera handle is released on error or early exit.
    """
    clock = clock or SystemClock()
    pattern = pattern or PatternSource()
    period = 1.0 / fps
    start = clock.now()
    next_deadline = start
    sent = 0

    try:
        while max_frames is None or sent < max_frames:
            if stop_event is not None and stop_event.is_set():
                break
            frame: np.ndarray = pattern.frame(clock.now() - start)
            sink.send(frame)
            sent += 1
            next_deadline += period
            delay = next_deadline - clock.now()
            if delay > 0:
                clock.sleep(delay)
    finally:
        # Never leave the camera handle open on error or early exit.
        sink.close()
    return sent


@dataclass
class OutputStats:
    """Counters the output loop maintains for the desktop/status display."""
    sent: int = 0
    slate: int = 0
    age_sum: float = 0.0  # sum of frame ages at send time, for averaging


def stream_slot(
    sink: FrameSink,
    slot: LatestFrameSlot,
    *,
    fps: float = 30.0,
    slate: np.ndarray | None = None,
    max_frames: int | None = None,
    stop_event: threading.Event | None = None,
    clock: Clock | None = None,
    stats: OutputStats | None = None,
) -> int:
    """Paced output loop for live phone frames (Milestone 3).

    Each tick publishes the freshest slot frame, or the neutral slate when
    the slot is empty/disarmed/stale (>2 s without input — PRD F07). Same
    deadline pacing and finally-close ownership as ``stream_pattern``.
    """
    clock = clock or SystemClock()
    slate = slate if slate is not None else make_slate()
    period = 1.0 / fps
    next_deadline = clock.now()
    sent = 0

    try:
        while max_frames is None or sent < max_frames:
            if stop_event is not None and stop_event.is_set():
                break
            now = clock.now()
            record = slot.get(now=now)
            sink.send(record.bgr if record is not None else slate)
            sent += 1
            if stats is not None:
                stats.sent += 1
                if record is None:
                    stats.slate += 1
                else:
                    stats.age_sum += now - record.received_mono
            next_deadline += period
            delay = next_deadline - clock.now()
            if delay > 0:
                clock.sleep(delay)
    finally:
        sink.close()
    return sent
