"""StreamHub: the single owner of pairing state and the live WebRTC peer.

One instance per ``serve`` process. It runs on a dedicated asyncio loop in a
background thread; the threaded HTTP handlers reach it through
``run_coroutine_threadsafe``. This keeps "one process owns session state"
true (PRD) while letting stdlib http.server stay synchronous.

Ownership rules:
- The hub owns the PairingManager and at most one CamBridgePeer.
- ``generation`` increments for every new peer attempt; frame/close callbacks
  carry it so stale events are dropped by the consumer (Milestone 3+).
- ``stop`` is the only path that revokes credentials, and it always closes
  the peer first — a new peer can never revive a stopped session.
"""

from __future__ import annotations

import asyncio
import logging
import threading
import time
from collections import deque
from typing import Callable

from .frames import LatestFrameSlot, video_frame_to_bgr
from .rtc import CamBridgePeer, NegotiationError
from .session import PairingManager, Session

log = logging.getLogger("cambridge.hub")

MAX_BODY_BYTES = 300 * 1024


class HubError(Exception):
    def __init__(self, status: int, message: str) -> None:
        super().__init__(message)
        self.status = status
        self.message = message


class StreamHub:
    def __init__(self,
                 on_frame: Callable[[int, object], None] | None = None,
                 on_state: Callable[[str], None] | None = None) -> None:
        self.pairing = PairingManager()
        self.slot = LatestFrameSlot()
        self._loop = asyncio.new_event_loop()
        self._thread = threading.Thread(target=self._run_loop,
                                        name="cambridge-asyncio", daemon=True)
        self._peer: CamBridgePeer | None = None
        self._on_frame = on_frame
        self._on_state = on_state
        self.frames_received = 0
        self.started = False
        self._pair_failures: deque[float] = deque()
        # Recovery deadlines (PRD state table):
        self.last_frame_mono = 0.0     # last decoded frame receive time
        self._loss_since: float | None = None  # when the current loss began
        self._watchdog_task: asyncio.Task | None = None

    # Pairing brute-force throttle: max 5 failed claims per 60 s (PRD §6).
    PAIR_FAIL_LIMIT = 5
    PAIR_FAIL_WINDOW_S = 60.0

    def _pair_throttled(self) -> bool:
        now = time.monotonic()
        while self._pair_failures and now - self._pair_failures[0] > self.PAIR_FAIL_WINDOW_S:
            self._pair_failures.popleft()
        return len(self._pair_failures) >= self.PAIR_FAIL_LIMIT

    # ---- loop lifecycle --------------------------------------------------

    def _run_loop(self) -> None:
        asyncio.set_event_loop(self._loop)
        self._loop.run_forever()

    def start(self) -> None:
        self._thread.start()
        self.started = True
        self._loop.call_soon_threadsafe(self._start_watchdog)

    def _start_watchdog(self) -> None:
        self._watchdog_task = self._loop.create_task(self._watchdog())

    async def _watchdog(self) -> None:
        """Server-side recovery deadlines, checked every second.

        - Peer present but no decoded frame for STALL_S -> close the peer so
          the phone's retry owner can renegotiate on a fresh generation.
        - Loss lasting LONG_LOSS_S without recovery -> revoke the session;
          the next heartbeat returns 401 and the phone must re-scan.
        """
        while True:
            await asyncio.sleep(1.0)
            try:
                await self._watchdog_tick()
            except Exception:
                log.exception("watchdog tick failed")

    STALL_S = 5.0
    LONG_LOSS_S = 30.0

    async def _watchdog_tick(self) -> None:
        peer = self._peer
        session = self.pairing.current_session()
        if peer is None or session is None or self.last_frame_mono <= 0:
            self._loss_since = None
            return
        now = time.monotonic()
        if now - self.last_frame_mono <= self.STALL_S:
            if self._loss_since is not None:
                self._loss_since = None  # recovered
                log.info("input recovered")
            return
        # Stalled: close the peer once; the loss clock keeps running.
        if self._loss_since is None:
            self._loss_since = now
            log.info("no frames for %.0fs — closing peer", self.STALL_S)
        if not peer.closed:
            await peer.close()
        self._peer = None
        if now - self._loss_since >= self.LONG_LOSS_S:
            log.info("loss exceeded %.0fs — revoking session",
                     self.LONG_LOSS_S)
            self.slot.clear()
            self.pairing.revoke()
            self._set_state("waiting")

    def shutdown(self) -> None:
        if not self.started:
            return

        async def _shutdown_async() -> None:
            if self._watchdog_task is not None:
                self._watchdog_task.cancel()
                try:
                    await self._watchdog_task
                except (asyncio.CancelledError, Exception):
                    pass
            self._loop.stop()

        asyncio.run_coroutine_threadsafe(_shutdown_async(), self._loop)
        self._thread.join(timeout=5)

    def _submit(self, coro, timeout: float = 15.0):
        """Run a coroutine on the hub loop from the HTTP thread."""
        return asyncio.run_coroutine_threadsafe(coro, self._loop).result(timeout)

    # ---- sync helpers for the HTTP layer ---------------------------------

    def issue_ticket(self) -> str:
        return self.pairing.issue_ticket()

    def pair_url(self, base: str, ticket: str) -> str:
        # Ticket rides in the fragment — never sent to the server by the browser.
        return f"{base}/#ticket={ticket}"

    def pair(self, ticket: str) -> dict:
        if self._pair_throttled():
            raise HubError(429, "too many failed attempts; wait a minute")
        session = self.pairing.claim_ticket(ticket)
        if session is None:
            self._pair_failures.append(time.monotonic())
            raise HubError(403, "invalid or expired pairing code")
        return {"credential": session.credential,
                "session_lifetime_s": int(session.expires_at
                                          - session.created_at),
                "display_name": "iPhone"}

    def _require_session(self, credential: str) -> Session:
        s = self.pairing.session_for_credential(credential)
        if s is None:
            raise HubError(401, "unknown or expired session")
        return s

    # ---- async operations -------------------------------------------------

    async def _handle_offer_async(self, credential: str, body: dict) -> dict:
        session = self._require_session(credential)
        if body.get("type") != "offer":
            raise HubError(400, "type must be 'offer'")
        generation = body.get("generation")
        if not isinstance(generation, int) or generation < session.generation:
            raise HubError(409, "stale generation")
        session.generation = generation
        session.state = "connecting"

        # Close any previous peer before creating the new one.
        if self._peer is not None:
            await self._peer.close()
        peer = CamBridgePeer(
            generation=generation,
            on_video_frame=self._frame_cb,
            on_closed=self._closed_cb,
        )
        self._peer = peer
        # Arm the frame slot for exactly this generation before media flows.
        self.slot.begin(generation)
        self.last_frame_mono = time.monotonic()  # stall clock starts at offer
        sdp = body.get("sdp")
        try:
            answer = await peer.handle_offer(sdp, "offer")
        except NegotiationError as exc:
            await peer.close()
            if self._peer is peer:
                self._peer = None
            raise HubError(400, str(exc)) from exc
        return answer

    def handle_offer(self, credential: str, body: dict) -> dict:
        return self._submit(self._handle_offer_async(credential, body))

    def heartbeat(self, credential: str) -> dict:
        session = self._require_session(credential)
        return {"intent": "streaming" if self._peer else "paired",
                "generation": session.generation}

    async def _stop_async(self) -> None:
        if self._peer is not None:
            await self._peer.close()
            self._peer = None
        self.slot.clear()
        self.pairing.revoke()
        self._set_state("waiting")

    def request_stop(self) -> None:
        self._submit(self._stop_async())

    # ---- peer callbacks ----------------------------------------------------

    def _frame_cb(self, generation: int, frame: object) -> None:
        # Drop frames from superseded peers, then convert ONCE to canvas BGR.
        current = self.pairing.current_session()
        if current is None or generation < current.generation:
            return
        try:
            bgr = video_frame_to_bgr(frame)  # type: ignore[arg-type]
        except Exception:
            log.exception("frame conversion failed")
            return
        self.slot.put(bgr, generation)
        self.frames_received += 1
        self.last_frame_mono = time.monotonic()
        if self._loss_since is not None:
            self._loss_since = None
        if self._on_frame:
            self._on_frame(generation, frame)

    def _closed_cb(self, generation: int) -> None:
        current = self.pairing.current_session()
        if current is None or generation != current.generation:
            return
        self.slot.clear()  # stale input -> neutral slate within 2 s (F07)
        self._set_state("interrupted")

    def _set_state(self, state: str) -> None:
        if self._on_state:
            self._on_state(state)
