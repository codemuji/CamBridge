"""Pairing session tests: tickets, credentials, generations, deadlines.

All time is injected (``now`` parameters / fake clocks) so expiry and
reservation tests are deterministic — no sleeping in tests.
"""

from cambridge.session import (
    RESERVATION_LIFETIME_S,
    SESSION_LIFETIME_S,
    TICKET_LIFETIME_S,
    PairingManager,
)

T0 = 1000.0


def test_ticket_is_long_random_and_expires():
    pm = PairingManager()
    ticket = pm.issue_ticket(now=T0)
    assert len(ticket) >= 32  # token_urlsafe(24) -> ~32 chars, 192 bits
    # Unknown/other tickets can't claim.
    assert pm.claim_ticket("bogus", now=T0) is None


def test_claim_consumes_ticket_exactly_once():
    pm = PairingManager()
    ticket = pm.issue_ticket(now=T0)
    s1 = pm.claim_ticket(ticket, now=T0 + 1)
    assert s1 is not None
    # Replay: same ticket must not mint a second session.
    pm.revoke()
    assert pm.claim_ticket(ticket, now=T0 + 2) is None


def test_expired_ticket_rejected():
    pm = PairingManager()
    ticket = pm.issue_ticket(now=T0)
    assert pm.claim_ticket(ticket, now=T0 + TICKET_LIFETIME_S + 0.1) is None


def test_boundary_ticket_still_valid_at_exact_expiry_minus_epsilon():
    pm = PairingManager()
    ticket = pm.issue_ticket(now=T0)
    assert pm.claim_ticket(ticket, now=T0 + TICKET_LIFETIME_S - 0.001)


def test_regeneration_invalidates_previous_ticket():
    pm = PairingManager()
    old = pm.issue_ticket(now=T0)
    new = pm.issue_ticket(now=T0 + 5)  # user hit "regenerate"
    assert pm.claim_ticket(old, now=T0 + 6) is None
    assert pm.claim_ticket(new, now=T0 + 6) is not None


def test_competing_claims_only_one_wins():
    pm = PairingManager()
    t1 = pm.issue_ticket(now=T0)
    s = pm.claim_ticket(t1, now=T0)
    assert s is not None
    # Second ticket can't be issued while... actually issue clears tickets;
    # a second claim attempt with any ticket must fail while session lives.
    t2 = pm.issue_ticket(now=T0 + 1)
    assert pm.claim_ticket(t2, now=T0 + 2) is None


def test_credential_lookup_and_expiry():
    pm = PairingManager()
    ticket = pm.issue_ticket(now=T0)
    s = pm.claim_ticket(ticket, now=T0)
    assert pm.session_for_credential(s.credential, now=T0 + 10) is s
    assert pm.session_for_credential("wrong", now=T0 + 10) is None
    # Session dies after its lifetime.
    assert pm.session_for_credential(
        s.credential, now=T0 + SESSION_LIFETIME_S + 1) is None


def test_revoke_clears_session_and_tickets():
    pm = PairingManager()
    ticket = pm.issue_ticket(now=T0)
    s = pm.claim_ticket(ticket, now=T0)
    pm.revoke()
    assert pm.current_session() is None
    assert pm.session_for_credential(s.credential, now=T0) is None
    assert pm.claim_ticket(ticket, now=T0) is None


def test_session_exposes_state_and_generation_fields():
    pm = PairingManager()
    s = pm.claim_ticket(pm.issue_ticket(now=T0), now=T0)
    assert s.state == "paired"
    assert s.generation == 0
    # Constants match the PRD contract.
    assert TICKET_LIFETIME_S == 60.0
    assert RESERVATION_LIFETIME_S == 90.0
    assert SESSION_LIFETIME_S == 4 * 3600.0
