"""Synthetic 1280x720 BGR test pattern with a moving marker.

The pattern exists so a frozen pipeline is visible: a static image can hide
one, but a bouncing marker and a millisecond clock cannot. Everything here is
deterministic given ``elapsed`` seconds, which keeps tests reproducible.
"""

from __future__ import annotations

import time

import numpy as np
from PIL import Image, ImageDraw, ImageFont

WIDTH = 1280
HEIGHT = 720

# Asymmetric bar set: no color appears in a mirrored position, so a flipped
# or rotated feed is obvious at a glance.
BAR_COLORS_RGB = [
    (235, 235, 235),  # white-ish
    (235, 235, 16),   # yellow
    (16, 235, 235),   # cyan
    (16, 235, 16),    # green
    (235, 16, 235),   # magenta
    (235, 16, 16),    # red
    (16, 16, 235),    # blue
]

MARKER_SIZE = 96
MARKER_SPEED_PX_S = 320.0


def _load_font(size: int) -> ImageFont.FreeTypeFont | ImageFont.ImageFont:
    try:
        return ImageFont.load_default(size=size)
    except TypeError:  # older Pillow without sized default font
        return ImageFont.load_default()


class PatternSource:
    """Generates fresh BGR frames. ``frame(elapsed)`` is a pure function."""

    def __init__(self, width: int = WIDTH, height: int = HEIGHT) -> None:
        self.width = width
        self.height = height
        self._bars = self._build_bars()
        self._font_big = _load_font(64)
        self._font_small = _load_font(36)

    def _build_bars(self) -> np.ndarray:
        """Static RGB bar field occupying the upper ~62% of the frame."""
        bar_h = int(self.height * 0.62)
        bar_w = self.width // len(BAR_COLORS_RGB)
        bars = np.zeros((bar_h, self.width, 3), dtype=np.uint8)
        for i, color in enumerate(BAR_COLORS_RGB):
            bars[:, i * bar_w : (i + 1) * bar_w] = color
        return bars

    def frame(self, elapsed: float) -> np.ndarray:
        """Return a contiguous uint8 BGR frame for ``elapsed`` seconds."""
        rgb = np.zeros((self.height, self.width, 3), dtype=np.uint8)
        rgb[: self._bars.shape[0]] = self._bars

        img = Image.fromarray(rgb, "RGB")
        draw = ImageDraw.Draw(img)

        # Corner labels make left/right unmistakable.
        draw.text((24, 8), "LEFT", font=self._font_big, fill=(0, 0, 0),
                  stroke_width=3, stroke_fill=(255, 255, 255))
        right_w = draw.textlength("RIGHT", font=self._font_big)
        draw.text((self.width - 24 - right_w, 8), "RIGHT", font=self._font_big,
                  fill=(0, 0, 0), stroke_width=3, stroke_fill=(255, 255, 255))

        # Millisecond clock: proves time is advancing, not just content.
        clock = f"{elapsed * 1000:9.1f} ms"
        clock_w = draw.textlength(clock, font=self._font_small)
        draw.text(((self.width - clock_w) / 2, self.height - 60), clock,
                  font=self._font_small, fill=(255, 255, 255),
                  stroke_width=2, stroke_fill=(0, 0, 0))

        # Moving marker: a white square with black border, bouncing L<->R.
        span = self.width + MARKER_SIZE
        x = int(abs((elapsed * MARKER_SPEED_PX_S) % (2 * span) - span)) - MARKER_SIZE // 2
        y = self.height // 2 - MARKER_SIZE // 2
        draw.rectangle([x, y, x + MARKER_SIZE, y + MARKER_SIZE],
                       fill=(0, 0, 0))
        draw.rectangle([x + 6, y + 6, x + MARKER_SIZE - 6, y + MARKER_SIZE - 6],
                       fill=(255, 255, 255))

        # PIL -> numpy -> BGR, guaranteed contiguous for downstream writers.
        bgr = np.asarray(img)[:, :, ::-1]
        return np.ascontiguousarray(bgr)


def elapsed_clock() -> float:
    """Monotonic seconds since an arbitrary epoch; used by the CLI."""
    return time.monotonic()
