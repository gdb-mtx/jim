"""A SPY flip is saved as done only once the account was actually rebalanced.

2026-12-24: the flip to full exposure was blocked by reconciliation, the new
scalar was saved anyway, and every later run read "No filter changes detected".
"""

from types import SimpleNamespace

import pytest

from data import filter_state
from scripts import filter_check

ARGS = SimpleNamespace(filter="spy", dry_run=False)


@pytest.fixture
def run(tmp_path, monkeypatch):
    """Run one check with SPY above its average; returns (state, calls, notes)."""
    monkeypatch.setattr(filter_state, "STATE_PATH", tmp_path / "filter_state.json")
    monkeypatch.setattr(filter_state, "_LOCK_PATH", tmp_path / "filter_state.lock")
    filter_state.save({"spy_scalar": 0.5, "spy_price": 728.7, "last_spy_flip": None})
    calls, notes = [], []
    monkeypatch.setattr(filter_check, "compute_filters",
                        lambda scope: {"spy_scalar": 1.0, "spy_price": 734.44, "spy_ma200": 732.49})
    monkeypatch.setattr(filter_check, "notify", lambda title, msg: notes.append((title, msg)))

    def _run(status):
        def fake_rebalance(account, **kw):
            calls.append(account)
            return {"account": account, "status": status, "orders": 0, "reason": "WST: missing"}
        monkeypatch.setattr(filter_check, "rebalance_account", fake_rebalance)
        filter_check._run_check(ARGS, "test")
        return filter_state.load(), calls, notes
    return _run


@pytest.mark.parametrize("status", ["position_mismatch", "locked", "price_error", "execute_error", "error"])
def test_blocked_flip_stays_pending_and_is_retried(run, status):
    state, calls, notes = run(status)
    assert state["spy_scalar"] == 0.5
    assert state["last_spy_flip"] is None
    assert state["spy_price"] == 734.44
    assert "NOT TRADED" in notes[-1][0] and "WST: missing" in notes[-1][1]

    state, calls, _ = run("executed")
    assert calls == [1, 1]
    assert state["spy_scalar"] == 1.0 and state["last_spy_flip"]


@pytest.mark.parametrize("status", ["executed", "no_trades"])
def test_traded_flip_is_saved_and_not_repeated(run, status):
    assert run(status)[0]["spy_scalar"] == 1.0
    _, calls, _ = run(status)
    assert calls == [1]


def test_dry_run_says_what_would_happen_and_saves_nothing(run, monkeypatch):
    monkeypatch.setattr(ARGS, "dry_run", True)
    calls, notes = [], []
    monkeypatch.setattr(filter_check, "notify", lambda *a: notes.append(a))
    monkeypatch.setattr(filter_check, "rebalance_account", lambda account, **kw: calls.append(kw["dry_run"]) or {
        "account": 1, "status": "dry_run", "would": "position_mismatch", "orders": 0,
        "reason": "WST: Jim expects 8, Alpaca shows 0"})
    filter_check._run_check(ARGS, "test")
    assert calls == [True] and filter_state.load()["spy_scalar"] == 0.5
    assert "acct 1 would be position_mismatch: WST" in notes[-1][1]
