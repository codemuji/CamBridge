"""Frame output sinks.

One seam, three implementations:

- ``FakeSink``   - records frames in memory; used by every test.
- ``VirtualCamSink`` - owns the real pyvirtualcam handle (OBS backend, BGR).
- The protocol itself keeps tests free of displays, drivers and hardware.

Resource ownership rule for Milestone 0: whoever calls ``open()`` must call
``close()`` exactly once, on success, failure and shutdown alike.
"""

from __future__ import annotations

from typing import Protocol, runtime_checkable

import numpy as np

WIDTH = 1280
HEIGHT = 720


@runtime_checkable
class FrameSink(Protocol):
    def open(self) -> None: ...
    def send(self, frame: np.ndarray) -> None: ...
    def close(self) -> None: ...


class FakeSink:
    """In-memory sink. ``max_frames`` bounds memory in long test runs."""

    def __init__(self, max_frames: int | None = None) -> None:
        self.frames: list[np.ndarray] = []
        self.send_count = 0
        self.is_open = False
        self._max_frames = max_frames
        self.fail_on_send: Exception | None = None

    def open(self) -> None:
        self.is_open = True

    def send(self, frame: np.ndarray) -> None:
        if not self.is_open:
            raise RuntimeError("FakeSink.send() before open()")
        if self.fail_on_send is not None:
            raise self.fail_on_send
        self.send_count += 1
        if self._max_frames is None or len(self.frames) < self._max_frames:
            self.frames.append(frame)

    def close(self) -> None:
        self.is_open = False

    @property
    def latest(self) -> np.ndarray | None:
        return self.frames[-1] if self.frames else None


class OutputUnavailable(RuntimeError):
    """The virtual camera could not be opened.

    ``kind`` is one of ``missing_backend``, ``missing_dependency``, ``busy``
    or ``unknown``. The OBS backend does not always distinguish "no device"
    from "device in use", so ``unknown`` deliberately reports both checks
    instead of guessing.
    """

    def __init__(self, kind: str, detail: str) -> None:
        super().__init__(detail)
        self.kind = kind
        self.detail = detail

    def guidance(self) -> str:
        if self.kind == "missing_dependency":
            return (
                "CamBridge's dependencies are not installed in this Python.\n"
                "  You are probably using the system Python, not the project "
                "venv.\n"
                "  From the repo root run:\n"
                "    .\\.venv\\Scripts\\python.exe -m pip install -e \".[dev]\"\n"
                "    .\\.venv\\Scripts\\python.exe -m cambridge pattern"
            )
        if self.kind == "missing_backend":
            return (
                "OBS Virtual Camera was not found.\n"
                "  1. Install OBS Studio from https://obsproject.com\n"
                "  2. In OBS: Tools -> Start Virtual Camera (it must be running)\n"
                "  3. Re-run: python -m cambridge pattern"
            )
        if self.kind == "busy":
            return (
                "OBS Virtual Camera appears to be in use by another application.\n"
                "  1. Close other apps using the camera (OBS preview, camera apps).\n"
                "  2. In OBS, toggle the Virtual Camera off and on.\n"
                "  3. Re-run: python -m cambridge pattern"
            )
        return (
            "Could not open the virtual camera; the cause is unclear.\n"
            "  Check BOTH of these, then retry:\n"
            "  1. Is OBS Studio installed and is its Virtual Camera running?\n"
            "     (OBS -> Tools -> Start Virtual Camera)\n"
            "  2. Is another app already holding the camera?\n"
            "     (camera apps, other streaming tools, a second CamBridge run)"
        )


def _classify_open_error(exc: Exception) -> OutputUnavailable:
    text = str(exc).lower()
    if "not found" in text or "not installed" in text or "did you install" in text:
        return OutputUnavailable("missing_backend", str(exc))
    if "busy" in text or "in use" in text or "already" in text:
        return OutputUnavailable("busy", str(exc))
    return OutputUnavailable("unknown", str(exc))


class VirtualCamSink:
    """Real output: OBS Virtual Camera via pyvirtualcam, BGR pixel format.

    pyvirtualcam is imported lazily inside ``open()`` so tests and the
    ``pattern`` fallback paths never require the native backend.
    """

    def __init__(self, width: int = WIDTH, height: int = HEIGHT,
                 fps: float = 30.0, backend: str = "obs") -> None:
        self.width = width
        self.height = height
        self.fps = fps
        self.backend = backend
        self._cam = None

    def open(self) -> None:
        try:
            import pyvirtualcam
        except ImportError as exc:
            raise OutputUnavailable(
                "missing_dependency",
                f"pyvirtualcam is not installed: {exc}",
            ) from exc
        try:
            self._cam = pyvirtualcam.Camera(
                self.width, self.height, self.fps,
                fmt=pyvirtualcam.PixelFormat.BGR,
                backend=self.backend,
            )
        except Exception as exc:
            raise _classify_open_error(exc) from exc

    def send(self, frame: np.ndarray) -> None:
        if self._cam is None:
            raise RuntimeError("VirtualCamSink.send() before open()")
        self._cam.send(frame)

    def close(self) -> None:
        if self._cam is not None:
            self._cam.close()
            self._cam = None
