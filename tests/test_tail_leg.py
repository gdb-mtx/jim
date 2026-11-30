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


def test_round_trips_price_from_fills_and_leave_the_open_buy():
    fills = [
        {"id": "b1", "side": "buy", "qty": 100.0, "price": 20.0, "at": "2026-11-06T14:32:00+00:00"},
        {"id": "s1", "side": "sell", "qty": 100.0, "price": 18.0, "at": "2026-11-10T14:35:00+00:00"},
        {"id": "b2", "side": "buy", "qty": 50.0, "price": 22.0, "at": "2026-11-27T14:36:00+00:00"},
    ]
    trades, open_buy = tail_leg.round_trips(fills, {"b1": 1.28, "s1": 0.95})
    assert open_buy["id"] == "b2"
    assert trades == [{
        "opened_at": "2026-11-06T14:32:00+00:00", "closed_at": "2026-11-10T14:35:00+00:00", "qty": 100.0,
        "entry_price": 20.0, "exit_price": 18.0, "pnl": -200.0, "pnl_pct": -0.1,
        "entry_ratio": 1.28, "exit_ratio": 0.95,
    }]
