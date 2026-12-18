import threading

import numpy as np
import pytest

from cambridge.frames import LatestFrameSlot, make_slate
from cambridge.output import (
    FakeSink,
    OutputUnavailable,
    VirtualCamSink,
    _classify_open_error,
)
from cambridge.pattern import HEIGHT, WIDTH, PatternSource
from cambridge.producer import stream_pattern, stream_slot


class FakeClock:
    """Deterministic clock: sleep() advances time instantly and is recorded."""

    def __init__(self) -> None:
        self.t = 0.0
        self.sleeps: list[float] = []

    def now(self) -> float:
        return self.t

    def sleep(self, seconds: float) -> None:
        assert seconds >= 0
        self.sleeps.append(seconds)
        self.t += seconds

    def advance(self, seconds: float) -> None:
        """Move time forward without recording a pacing sleep (render cost)."""
        self.t += seconds


class SlowPattern:
    """Simulates a renderer slower than the frame period."""

    def __init__(self, clock: FakeClock, cost: float) -> None:
        self._clock = clock
        self._cost = cost
        self._n = 0

    def frame(self, elapsed: float) -> np.ndarray:
        self._clock.advance(self._cost)
        self._n += 1
        return np.zeros((4, 4, 3), dtype=np.uint8)


def test_fake_sink_records_frames():
    sink = FakeSink()
    sink.open()
    sink.send(np.zeros((2, 2, 3), dtype=np.uint8))
    assert sink.send_count == 1
    assert sink.latest is not None
    sink.close()
    assert not sink.is_open


def test_send_before_open_fails():
    sink = FakeSink()
    with pytest.raises(RuntimeError):
        sink.send(np.zeros((1, 1, 3), dtype=np.uint8))


def test_pacing_sends_at_requested_fps():
    sink = FakeSink()
    sink.open()
    clock = FakeClock()
    sent = stream_pattern(sink, fps=30.0, max_frames=30,
                          clock=clock, pattern=PatternSource())
    assert sent == 30
    assert sink.send_count == 30
    # ~1 second of simulated time was slept through in ~33ms chunks.
    assert abs(sum(clock.sleeps) - 1.0) < 0.01
    assert all(0 < s <= 1.0 / 30.0 + 1e-9 for s in clock.sleeps)
    assert not sink.is_open  # closed by stream_pattern's finally


def test_slow_producer_never_bursts():
    """Render slower than the period -> zero sleeps, one frame per iteration.

    The deadline falls behind but the loop still sends at most one frame per
    pass; it does not try to 'catch up' with a burst.
    """
    sink = FakeSink()
    sink.open()
    clock = FakeClock()
    sent = stream_pattern(sink, fps=30.0, max_frames=10,
                          clock=clock, pattern=SlowPattern(clock, 0.05))
    assert sent == 10
    assert clock.sleeps == []


def test_sink_closed_on_send_failure():
    sink = FakeSink()
    sink.open()
    sink.fail_on_send = RuntimeError("boom")
    with pytest.raises(RuntimeError, match="boom"):
        stream_pattern(sink, fps=30.0, max_frames=5,
                       clock=FakeClock(), pattern=PatternSource())
    assert not sink.is_open


def test_stop_event_halts_promptly():
    sink = FakeSink()
    sink.open()
    stop = threading.Event()
    stop.set()
    sent = stream_pattern(sink, fps=30.0, stop_event=stop,
                          clock=FakeClock(), pattern=PatternSource())
    assert sent == 0


def test_open_error_classification():
    missing = _classify_open_error(RuntimeError(
        "'obs' backend: OBS Virtual Camera device not found! Did you install OBS?"))
    assert missing.kind == "missing_backend"

    busy = _classify_open_error(RuntimeError("device is busy / already in use"))
    assert busy.kind == "busy"

    weird = _classify_open_error(RuntimeError("something unexpected"))
    assert weird.kind == "unknown"
    # Unknown errors must still offer both checks, per AGENT.md.
    assert "Check BOTH" in weird.guidance()


def _canvas(color=(0, 0, 0)) -> "np.ndarray":
    return np.full((HEIGHT, WIDTH, 3), color, dtype=np.uint8)


def test_stream_slot_sends_slate_when_empty():
    sink = FakeSink()
    sink.open()
    clock = FakeClock()
    sent = stream_slot(sink, LatestFrameSlot(), fps=30.0, max_frames=5,
                       clock=clock, slate=_canvas())
    assert sent == 5
    assert sink.send_count == 5
    # Every send was the slate (disarmed slot -> slate).
    assert all(np.array_equal(f, _canvas()) for f in sink.frames)


def test_stream_slot_prefers_fresh_frame_then_falls_back_to_slate():
    sink = FakeSink(max_frames=100)
    sink.open()
    slot = LatestFrameSlot(stale_after=2.0)
    slot.begin(1)
    live = _canvas((200, 0, 0))

    clock = FakeClock()
    # Deterministic stepping: run 3 frames, inject a live frame before the
    # 2nd tick by wrapping clock.sleep.
    orig_sleep = clock.sleep
    state = {"n": 0}

    def sleep_then_put(seconds):
        state["n"] += 1
        if state["n"] == 1:
            slot.put(live, generation=1, now=clock.t)
        orig_sleep(seconds)

    clock.sleep = sleep_then_put
    stream_slot(sink, slot, fps=30.0, max_frames=4, clock=clock,
                slate=_canvas())

    kinds = ["live" if np.array_equal(f, live) else "slate" for f in sink.frames]
    assert kinds[0] == "slate"          # nothing yet
    assert kinds[1] == "live"           # injected frame published
    # After ~4 ticks * 33ms the frame is still fresh (<2s) — all live.
    assert kinds[2:] == ["live", "live"]


def test_stream_slot_stale_input_becomes_slate():
    sink = FakeSink()
    sink.open()
    slot = LatestFrameSlot(stale_after=0.05)  # tiny window for the test
    slot.begin(1)
    slot.put(_canvas((9, 9, 9)), generation=1, now=0.0)

    clock = FakeClock()
    # fps=10 -> each tick advances ~0.1 s; stale_after=0.05 s means only the
    # first tick sees the frame as fresh.
    stream_slot(sink, slot, fps=10.0, max_frames=3, clock=clock,
                slate=_canvas())
    first = sink.frames[0]
    rest = sink.frames[1:]
    assert np.array_equal(first, _canvas((9, 9, 9)))
    assert all(np.array_equal(f, _canvas()) for f in rest)


@pytest.mark.hardware
def test_virtualcam_open_close_roundtrip():
    """Real OBS backend check. Skips with a reason when OBS is absent."""
    sink = VirtualCamSink()
    try:
        sink.open()
    except OutputUnavailable as exc:
        pytest.skip(f"virtual camera unavailable: {exc.kind}: {exc.detail}")
    try:
        sink.send(np.zeros((720, 1280, 3), dtype=np.uint8))
    finally:
        sink.close()
    assert sink._cam is None
