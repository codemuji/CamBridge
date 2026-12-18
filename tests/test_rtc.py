"""Loopback WebRTC test: two aiortc peers in one process.

The offerer plays a synthetic moving track; CamBridgePeer answers and must
deliver changing decoded frames — the Milestone 2 proof that negotiation,
ICE (host candidates on loopback, no STUN) and track consumption work.
"""

import asyncio
from fractions import Fraction
from unittest.mock import AsyncMock, MagicMock

import av
import numpy as np
import pytest
from aiortc import RTCPeerConnection, RTCConfiguration, RTCSessionDescription
from aiortc.mediastreams import VideoStreamTrack

from cambridge.rtc import CamBridgePeer, NegotiationError, wait_ice_complete


class SyntheticVideoTrack(VideoStreamTrack):
    """64x64 RGB track whose pixels encode a frame counter — proves fresh
    frames arrive, not just 'a stream exists'."""

    kind = "video"

    def __init__(self) -> None:
        super().__init__()
        self._pts = 0
        self._n = 0

    async def recv(self) -> av.VideoFrame:
        await asyncio.sleep(1 / 30)
        self._pts += 1
        self._n += 1
        frame = av.VideoFrame(width=64, height=64, format="rgb24")
        arr = np.full((64, 64, 3), self._n % 256, dtype=np.uint8)
        arr[::2] = 255 - arr[::2]  # stripes so frames are visually distinct
        frame.planes[0].update(arr.tobytes())
        frame.pts = self._pts
        frame.time_base = Fraction(1, 30)
        return frame


async def negotiate(pc: RTCPeerConnection) -> str:
    offer = await pc.createOffer()
    await pc.setLocalDescription(offer)
    await wait_ice_complete(pc)
    return pc.localDescription.sdp


@pytest.mark.asyncio
async def test_loopback_video_track_delivers_changing_frames():
    received = []

    answerer = CamBridgePeer(generation=1,
                             on_video_frame=lambda g, f: received.append((g, f)))
    offerer = RTCPeerConnection(configuration=RTCConfiguration(iceServers=[]))
    offerer.addTrack(SyntheticVideoTrack())

    sdp = await negotiate(offerer)
    answer = await answerer.handle_offer(sdp, "offer")
    await offerer.setRemoteDescription(
        RTCSessionDescription(sdp=answer["sdp"], type=answer["type"]))

    try:
        await asyncio.sleep(2.0)
    finally:
        await answerer.close()
        await offerer.close()

    assert len(received) > 10, f"only {len(received)} frames in 2s"
    assert all(g == 1 for g, _ in received)
    # Frames must actually change (not the same decoded image repeated).
    first = received[0][1].to_ndarray()
    last = received[-1][1].to_ndarray()
    assert not np.array_equal(first, last)


@pytest.mark.asyncio
async def test_rejects_wrong_sdp_type_and_oversize():
    peer = CamBridgePeer(generation=1)
    try:
        with pytest.raises(NegotiationError):
            await peer.handle_offer("v=0\r\n", "answer")
        with pytest.raises(NegotiationError):
            await peer.handle_offer("x" * (300 * 1024), "offer")
    finally:
        await peer.close()


@pytest.mark.asyncio
async def test_non_video_track_rejected_at_handler():
    """_on_track stops audio and extra video tracks without consuming them."""
    peer = CamBridgePeer(generation=1)
    try:
        audio = MagicMock()
        audio.kind = "audio"
        peer._on_track(audio)
        audio.stop.assert_called_once()

        video1 = MagicMock()
        video1.kind = "video"
        video1.recv = AsyncMock(side_effect=asyncio.CancelledError)
        peer._on_track(video1)          # accepted -> consumer task starts
        await asyncio.sleep(0)          # let the consumer task begin
        video2 = MagicMock()
        video2.kind = "video"
        peer._on_track(video2)          # extra -> stopped
        video2.stop.assert_called_once()
    finally:
        await peer.close()
