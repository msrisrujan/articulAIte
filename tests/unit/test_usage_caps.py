from __future__ import annotations

from app.settings import Settings
from app.usage.ledger import CapDecision, UsageLedger, check_caps

CAPS = dict(session_cap=0.5, day_cap=5.0, warn_fraction=0.8)


def test_allow_warn_deny() -> None:
    assert check_caps(session_used=0.0, day_used=0.0, reserve=0.1, **CAPS).decision is CapDecision.ALLOW
    assert check_caps(session_used=0.3, day_used=0.0, reserve=0.1, **CAPS).decision is CapDecision.WARN
    deny = check_caps(session_used=0.45, day_used=0.0, reserve=0.1, **CAPS)
    assert deny.decision is CapDecision.DENY and "session" in (deny.reason or "")
    day = check_caps(session_used=0.0, day_used=4.95, reserve=0.1, **CAPS)
    assert day.decision is CapDecision.DENY and "daily" in (day.reason or "")


def test_ledger_keeps_reservation_when_cost_unknown(settings: Settings, factory) -> None:  # type: ignore[no-untyped-def]
    ledger = UsageLedger(factory, settings)
    a = ledger.reserve(session_id=None, role="smoke", amount=0.1)
    ledger.reconcile(
        a, model=None, reported_cost=None, input_tokens=None, output_tokens=None, outcome="success"
    )
    b = ledger.reserve(session_id=None, role="smoke", amount=0.1)
    ledger.reconcile(b, model="m", reported_cost=0.02, input_tokens=10, output_tokens=5, outcome="success")
    _, day = ledger.used(None)
    assert abs(day - 0.12) < 1e-9  # unknown counts as the reserved 0.10, never zero
