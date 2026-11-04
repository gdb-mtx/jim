"""VIXY tail-leg pilot sizing (execution/tail_leg.py)."""

from types import SimpleNamespace

import execution.alpaca_broker as ab
from execution import tail_leg


def test_pilot_is_sized_on_the_active_book_only(tmp_path, monkeypatch):
    """Retired A2 still holds cash; it must not inflate the pilot (2026-11-04)."""
    equity = {1: 100_000.0, 2: 94_000.0, 3: 100_000.0}

    class FakeBroker:
        def __init__(self, account):
            acct = SimpleNamespace(equity=equity[account], cash=equity[account])
            self.api = SimpleNamespace(get_account=lambda: acct)

    monkeypatch.setattr(ab, "AlpacaBroker", FakeBroker)
    monkeypatch.setattr(ab, "active_accounts", lambda: [1])
    monkeypatch.setattr(tail_leg, "STATE_PATH", tmp_path / "tail_leg_state.json")
    assert tail_leg.enter_tail_leg(1.12, dry_run=True) == {"status": "dry_run", "notional": 5_000.0}
