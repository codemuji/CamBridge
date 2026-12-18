import numpy as np
import pytest

from cambridge.pattern import HEIGHT, WIDTH, PatternSource


@pytest.fixture
def source() -> PatternSource:
    return PatternSource()


def test_frame_shape_dtype_and_layout(source):
    frame = source.frame(0.0)
    assert frame.shape == (HEIGHT, WIDTH, 3)
    assert frame.dtype == np.uint8
    assert frame.flags["C_CONTIGUOUS"]


def test_bgr_channel_order(source):
    """The rightmost bar is blue RGB(16,16,235) -> BGR(235,16,16)."""
    frame = source.frame(0.0)
    bar_h = int(HEIGHT * 0.62)
    y = bar_h // 2
    # Sample inside the last (rightmost) bar, away from edges and the marker.
    x = WIDTH - WIDTH // (2 * 7) - 8
    b, g, r = frame[y, x]
    assert b > 200 and g < 60 and r < 60

    # Leftmost bar is near-white -> all channels high in BGR too.
    x_left = WIDTH // (2 * 7) + 8
    b, g, r = frame[y, x_left]
    assert b > 200 and g > 200 and r > 200


def test_marker_moves(source):
    a = source.frame(0.0)
    b = source.frame(0.5)
    assert not np.array_equal(a, b)


def test_clock_text_advances(source):
    """Bottom strip differs between t=0 and t=1s even ignoring the marker."""
    a = source.frame(0.0)[HEIGHT - 60 :, :, :]
    b = source.frame(1.0)[HEIGHT - 60 :, :, :]
    assert not np.array_equal(a, b)


def test_frame_is_deterministic(source):
    assert np.array_equal(source.frame(2.5), source.frame(2.5))
