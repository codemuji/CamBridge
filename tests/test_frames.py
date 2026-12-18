import numpy as np
import pytest

from cambridge.frames import (
    LatestFrameSlot,
    letterbox_bgr,
    make_slate,
    video_frame_to_bgr,
)
from cambridge.pattern import HEIGHT, WIDTH


def test_letterbox_preserves_aspect_and_pads():
    # 640x480 (4:3) into 16:9 canvas -> pillarboxed, not stretched.
    rgb = np.zeros((480, 640, 3), dtype=np.uint8)
    rgb[:, :, 0] = 200  # red channel high
    out = letterbox_bgr(rgb)
    assert out.shape == (HEIGHT, WIDTH, 3)
    assert out.dtype == np.uint8 and out.flags["C_CONTIGUOUS"]
    # Content region is centered: left padding column is background color.
    assert tuple(out[360, 10]) == (20, 16, 16)  # BGR of RGB(16,16,20)
    # Center pixel came from source (red -> BGR has R=200).
    assert out[360, WIDTH // 2][2] == 200


def test_letterbox_portrait_and_odd_sizes():
    for shape in [(1080, 1920, 3), (100, 333, 3), (333, 100, 3)]:
        rgb = np.random.default_rng(0).integers(0, 255, shape, dtype=np.uint8)
        out = letterbox_bgr(rgb)
        assert out.shape == (HEIGHT, WIDTH, 3)


def test_letterbox_rejects_bad_input():
    with pytest.raises(ValueError):
        letterbox_bgr(np.zeros((10, 10), dtype=np.uint8))
    with pytest.raises(ValueError):
        letterbox_bgr(np.zeros((0, 10, 3), dtype=np.uint8))


def test_make_slate_shape():
    slate = make_slate()
    assert slate.shape == (HEIGHT, WIDTH, 3)
    assert slate.dtype == np.uint8


def test_slot_lifecycle():
    slot = LatestFrameSlot()
    frame = np.zeros((HEIGHT, WIDTH, 3), dtype=np.uint8)

    # Disarmed: nothing publishes.
    assert slot.put(frame, generation=1) is False
    assert slot.get() is None

    slot.begin(1)
    assert slot.put(frame, generation=1) is True
    rec = slot.get()
    assert rec is not None and rec.generation == 1 and rec.seq == 1

    # Newer generation re-arms; old gen frames are rejected.
    slot.begin(2)
    assert slot.put(frame, generation=1) is False
    assert slot.put(frame, generation=2) is True

    # clear() disarms everything.
    slot.clear()
    assert slot.put(frame, generation=2) is False
    assert slot.get() is None


def test_slot_stale_after_timeout():
    slot = LatestFrameSlot(stale_after=2.0)
    slot.begin(1)
    slot.put(np.zeros((4, 4, 3), dtype=np.uint8), generation=1, now=100.0)
    assert slot.get(now=101.9) is not None
    assert slot.get(now=102.1) is None  # exactly past 2 s


def test_slot_drops_counted():
    slot = LatestFrameSlot()
    slot.begin(1)
    f = np.zeros((4, 4, 3), dtype=np.uint8)
    slot.put(f, 1)
    slot.put(f, 1)
    assert slot.dropped == 1
    assert slot.rejected == 0


def test_video_frame_to_bgr_real_av_frame():
    """End-to-end: an av.VideoFrame (as aiortc delivers) -> canvas BGR."""
    av = pytest.importorskip("av")
    from fractions import Fraction

    frame = av.VideoFrame(width=64, height=64, format="rgb24")
    frame.planes[0].update(np.full((64, 64, 3), 255, dtype=np.uint8).tobytes())
    frame.pts = 0
    frame.time_base = Fraction(1, 30)

    out = video_frame_to_bgr(frame)
    assert out.shape == (HEIGHT, WIDTH, 3)
    assert out.dtype == np.uint8 and out.flags["C_CONTIGUOUS"]


def test_video_frame_to_bgr_yuv420p():
    """Decoder-realistic format: yuv420p must also convert cleanly."""
    av = pytest.importorskip("av")
    from fractions import Fraction

    frame = av.VideoFrame(width=64, height=64, format="yuv420p")
    for plane in frame.planes:
        plane.update(bytes(plane.buffer_size))
    frame.pts = 0
    frame.time_base = Fraction(1, 30)

    out = video_frame_to_bgr(frame)
    assert out.shape == (HEIGHT, WIDTH, 3)
