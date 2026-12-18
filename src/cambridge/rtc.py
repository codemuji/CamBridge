"""WebRTC peer handling via aiortc.

Contract implemented here (PRD section 5):
- Explicit EMPTY ICE server lists on the peer — no STUN/TURN, ever. Media must
  stay on the LAN; a silent fallback to a public discovery server is forbidden.
- One complete offer/answer per attempt: we wait for ICE gathering to finish
  before returning the answer SDP (no trickle ICE in v1).
- A single incoming VIDEO track is accepted; audio and extra tracks are
  rejected immediately.
- ``generation`` is captured by callers and checked in callbacks so events
  from a superseded peer can never revive a stopped session.
- All waits have finite timeouts; nothing awaits while holding session locks.
"""

from __future__ import annotations

import asyncio
import logging
from typing import Awaitable, Callable

from aiortc import RTCPeerConnection, RTCConfiguration, RTCSessionDescription
from aiortc.mediastreams import MediaStreamTrack

log = logging.getLogger("cambridge.rtc")

MAX_SDP_BYTES = 256 * 1024      # reject oversized offers before parsing
OFFER_TIMEOUT_S = 12.0          # PRD: 12 s per negotiation attempt
ICE_TIMEOUT_S = 8.0


class NegotiationError(Exception):
    pass


def _new_peer() -> RTCPeerConnection:
    # iceServers=[] is explicit: no STUN, no TURN, LAN-only media path.
    return RTCPeerConnection(configuration=RTCConfiguration(iceServers=[]))


async def wait_ice_complete(pc: RTCPeerConnection,
                            timeout: float = ICE_TIMEOUT_S) -> None:
    """Block until the local ICE agent finishes gathering candidates."""
    if pc.iceGatheringState == "complete":
        return
    loop = asyncio.get_running_loop()
    done = loop.create_future()

    def check(_ev=None) -> None:
        if pc.iceGatheringState == "complete" and not done.done():
            done.set_result(None)

    pc.add_listener("icegatheringstatechange", check)
    check()
    try:
        await asyncio.wait_for(done, timeout)
    except asyncio.TimeoutError:
        raise NegotiationError("ICE gathering timed out") from None
    finally:
        pc.remove_listener("icegatheringstatechange", check)


class CamBridgePeer:
    """The laptop side of one connection attempt.

    ``on_video_frame`` is invoked for every decoded frame (an ``av.VideoFrame``)
    from the accepted track. ``generation`` tags every callback so the owner
    can discard stale events.
    """

    def __init__(
        self,
        generation: int,
        on_video_frame: Callable[[int, object], None] | None = None,
        on_closed: Callable[[int], None] | None = None,
    ) -> None:
        self.generation = generation
        self.pc = _new_peer()
        self._on_video_frame = on_video_frame
        self._on_closed = on_closed
        self._consumer: asyncio.Task | None = None
        self._track: MediaStreamTrack | None = None
        self.closed = False
        self.pc.on("track", self._on_track)
        self.pc.on("connectionstatechange", self._on_conn_state)

    # ---- callbacks -----------------------------------------------------

    def _on_track(self, track: MediaStreamTrack) -> None:
        if track.kind != "video":
            log.info("rejecting non-video track kind=%s", track.kind)
            track.stop()
            return
        if self._track is not None:
            log.info("rejecting extra video track")
            track.stop()
            return
        self._track = track
        self._consumer = asyncio.ensure_future(self._consume(track))

    async def _consume(self, track: MediaStreamTrack) -> None:
        try:
            while True:
                frame = await track.recv()
                if self._on_video_frame:
                    self._on_video_frame(self.generation, frame)
        except asyncio.CancelledError:
            raise
        except Exception:
            log.exception("video consumer ended")

    def _on_conn_state(self) -> None:
        if self.pc.connectionState in ("failed", "closed", "disconnected"):
            if self._on_closed:
                self._on_closed(self.generation)

    # ---- negotiation ----------------------------------------------------

    async def handle_offer(self, sdp: str, sdp_type: str,
                           timeout: float = OFFER_TIMEOUT_S) -> dict:
        """Apply a remote offer and return the local answer.

        Raises NegotiationError on malformed input, wrong type, oversized
        SDP, or timeout. The caller decides what to do with the peer on
        failure (close it).
        """
        if sdp_type != "offer":
            raise NegotiationError(f"expected offer, got {sdp_type!r}")
        if not isinstance(sdp, str) or len(sdp.encode()) > MAX_SDP_BYTES:
            raise NegotiationError("offer missing or too large")
        # aiortc parses leniently — enforce minimal SDP shape ourselves so
        # garbage can't produce a meaningless "successful" negotiation.
        if "v=0" not in sdp or "\r\nm=" not in sdp and "\nm=" not in sdp:
            raise NegotiationError("malformed SDP offer")
        try:
            await asyncio.wait_for(
                self._negotiate(sdp), timeout)
        except asyncio.TimeoutError:
            raise NegotiationError("negotiation timed out") from None
        except NegotiationError:
            raise
        except Exception as exc:
            # Malformed SDP, unsupported codec, ICE failure — all become a
            # clean 400-class error for the API layer.
            raise NegotiationError(f"negotiation failed: {exc}") from exc
        answer = self.pc.localDescription
        if answer is None or answer.sdp is None:
            raise NegotiationError("no local description after negotiation")
        return {"type": answer.type, "sdp": answer.sdp,
                "generation": self.generation}

    async def _negotiate(self, sdp: str) -> None:
        await self.pc.setRemoteDescription(
            RTCSessionDescription(sdp=sdp, type="offer"))
        answer = await self.pc.createAnswer()
        await self.pc.setLocalDescription(answer)
        # PRD: wait for complete candidate gathering before answering.
        await wait_ice_complete(self.pc)

    # ---- teardown -------------------------------------------------------

    async def close(self) -> None:
        if self.closed:
            return
        self.closed = True
        if self._consumer is not None:
            self._consumer.cancel()
            try:
                await self._consumer
            except (asyncio.CancelledError, Exception):
                pass
            self._consumer = None
        if self._track is not None:
            self._track.stop()
            self._track = None
        await self.pc.close()
