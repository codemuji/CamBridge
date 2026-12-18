"""StreamHub watchdog: stall -> close peer, long loss -> revoke session."""

import time
from unittest.mock import AsyncMock

import pytest

from cambridge.hub import StreamHub


def _paired_hub() -> StreamHub:
    hub = StreamHub()
    ticket = hub.pairing.issue_ticket()
    assert hub.pairing.claim_ticket(ticket) is not None
    return hub


def _fake_peer() -> AsyncMock:
    peer = AsyncMock()
    peer.closed = False

    async def _close():
        peer.closed = True

    peer.close = _close
    return peer


@pytest.mark.asyncio
async def test_watchdog_closes_stalled_peer():
    hub = _paired_hub()
    peer = _fake_peer()
    hub._peer = peer
    hub.last_frame_mono = time.monotonic() - 10.0  # > STALL_S ago

    await hub._watchdog_tick()
    assert peer.closed is True
    assert hub._peer is None
    assert hub._loss_since is not None


@pytest.mark.asyncio
async def test_watchdog_revokes_after_long_loss():
    hub = _paired_hub()
    peer = _fake_peer()
    hub._peer = peer
    hub.last_frame_mono = time.monotonic() - 40.0
    hub._loss_since = time.monotonic() - 35.0  # loss began > LONG_LOSS_S ago

    await hub._watchdog_tick()
    assert hub.pairing.current_session() is None
    assert hub.slot.get() is None


@pytest.mark.asyncio
async def test_watchdog_ignores_fresh_frames():
    hub = _paired_hub()
    peer = _fake_peer()
    hub._peer = peer
    hub.last_frame_mono = time.monotonic()  # fresh

    await hub._watchdog_tick()
    assert peer.closed is False
    assert hub._peer is peer
    assert hub._loss_since is None


@pytest.mark.asyncio
async def test_watchdog_idle_without_peer():
    hub = _paired_hub()
    await hub._watchdog_tick()  # no peer -> no-op, no crash
    assert hub._loss_since is None
