"""Pairing sessions: one-use tickets, bearer credentials, generations.

Security model (PRD section 5/6):
- A QR carries a random ticket (>=128 bits) in the URL *fragment* — fragments
  are never sent to the server in HTTP requests, so the ticket only reaches
  /api/pair when the page's JS explicitly POSTs it. The page then strips the
  fragment with history.replaceState.
- Tickets are single-use and short-lived (60 s). Claiming one atomically
  reserves the single sender slot for the session.
- The session credential is an opaque random bearer token held in memory
  only — never logged, never persisted.
- ``generation`` increments on every new peer attempt; callbacks capture it
  so late events from an old peer can be ignored (Milestone 3/4 rely on this).

All deadlines use ``time.monotonic`` — wall-clock changes must not extend or
shorten session lifetimes.
"""

from __future__ import annotations

import hmac
import secrets
import time
from dataclasses import dataclass, field

TICKET_BYTES = 24  # 192 bits of randomness
TICKET_LIFETIME_S = 60.0
CREDENTIAL_BYTES = 32
RESERVATION_LIFETIME_S = 90.0   # paired -> first offer window (PRD state table)
SESSION_LIFETIME_S = 4 * 3600.0 # PRD: sessions expire after four hours


@dataclass
class Ticket:
    value: str
    expires_at: float  # monotonic


@dataclass
class Session:
    credential: str
    created_at: float
    expires_at: float
    generation: int = 0
    state: str = "paired"  # paired -> connecting -> live -> ...
    phone_label: str = ""

    def is_expired(self, now: float) -> bool:
        return now >= self.expires_at


@dataclass
class PairingManager:
    """Owns tickets and the single active session. One instance per process —
    in-memory ownership is deliberate (PRD: one process owns the session)."""

    _tickets: dict[str, Ticket] = field(default_factory=dict)
    _session: Session | None = None
    _session_lock_time: float = 0.0

    # ---- tickets ------------------------------------------------------

    def issue_ticket(self, now: float | None = None) -> str:
        """Create a fresh one-use ticket. Regeneration invalidates older
        *unclaimed* tickets by simply overwriting the map entry role: we keep
        only the newest ticket (F02: regenerate invalidates previous codes)."""
        now = time.monotonic() if now is None else now
        self._tickets.clear()  # one outstanding QR at a time
        value = secrets.token_urlsafe(TICKET_BYTES)
        self._tickets[value] = Ticket(value=value,
                                      expires_at=now + TICKET_LIFETIME_S)
        return value

    def claim_ticket(self, ticket: str,
                     now: float | None = None) -> Session | None:
        """Atomically consume a ticket and create the session.

        Returns the new Session, or None if the ticket is unknown, expired,
        replayed, or a session already holds the slot. 'Atomic' here means a
        single dict pop + check under one method call — the GIL makes the
        pop itself atomic, and there is no await between check and claim.
        """
        now = time.monotonic() if now is None else now
        if self._session is not None and not self._session.is_expired(now):
            return None  # slot taken: competing claims cannot replace a live sender
        t = self._tickets.pop(ticket, None)
        if t is None or now >= t.expires_at:
            return None
        credential = secrets.token_urlsafe(CREDENTIAL_BYTES)
        self._session = Session(
            credential=credential,
            created_at=now,
            expires_at=now + SESSION_LIFETIME_S,
            state="paired",
        )
        return self._session

    # ---- session ------------------------------------------------------

    def session_for_credential(self, credential: str,
                               now: float | None = None) -> Session | None:
        now = time.monotonic() if now is None else now
        s = self._session
        if (s is None or s.is_expired(now)
                or not hmac.compare_digest(s.credential, credential)):
            return None
        return s

    def revoke(self) -> None:
        """Stop everything: drop session and all outstanding tickets."""
        self._session = None
        self._tickets.clear()

    def current_session(self) -> Session | None:
        return self._session
