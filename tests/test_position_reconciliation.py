"""Tests for the pre-rebalance position reconciliation guard."""

import json
from pathlib import Path

import pytest

from execution.position_reconciliation import (
    ReconciliationResult,
    check_position_consistency,
    save_expected_positions,
)


@pytest.fixture()
def state_dir(tmp_path, monkeypatch):
    monkeypatch.setattr(
        "execution.position_reconciliation.STATE_DIR", tmp_path
    )
    return tmp_path


def test_no_prior_state_passes(state_dir):
    result = check_position_consistency(4, {"BTC/USD": 0.5, "LINK/USD": 3000})
    assert result.consistent is True
    assert "no prior state" in result.details


def test_matching_positions_pass(state_dir):
    save_expected_positions(4, {"BTC/USD": 0.5, "LINK/USD": 3000.0})
    result = check_position_consistency(4, {"BTC/USD": 0.5, "LINK/USD": 3000.0})
    assert result.consistent is True


def test_small_drift_within_tolerance_passes(state_dir):
    save_expected_positions(4, {"BTC/USD": 0.500, "LINK/USD": 3000.0})
    result = check_position_consistency(
        4, {"BTC/USD": 0.502, "LINK/USD": 3010.0}
    )
    assert result.consistent is True


def test_unexpected_symbol_detected(state_dir):
    save_expected_positions(4, {"BTC/USD": 0.5, "LINK/USD": 3000.0})
    result = check_position_consistency(
        4,
        {"BTC/USD": 0.5, "LINK/USD": 3000.0, "ADA/USD": 175000.0},
    )
    assert result.consistent is False
    assert any(m["type"] == "unexpected" for m in result.mismatches)
    assert any(m["symbol"] == "ADA/USD" for m in result.mismatches)


def test_missing_symbol_detected(state_dir):
    save_expected_positions(4, {"BTC/USD": 0.5, "LINK/USD": 3000.0})
    result = check_position_consistency(
        4,
        {"BTC/USD": 0.5},
        prices={"LINK/USD": 10.0},
    )
    assert result.consistent is False
    assert any(m["type"] == "missing" and m["symbol"] == "LINK/USD" for m in result.mismatches)


def test_missing_dust_ignored(state_dir):
    save_expected_positions(4, {"BTC/USD": 0.5, "DOT/USD": 0.5})
    result = check_position_consistency(
        4,
        {"BTC/USD": 0.5},
        prices={"DOT/USD": 1.50},
    )
    assert result.consistent is True


def test_qty_drift_detected(state_dir):
    save_expected_positions(4, {"BTC/USD": 0.58})
    result = check_position_consistency(4, {"BTC/USD": 0.018})
    assert result.consistent is False
    assert any(m["type"] == "qty_drift" for m in result.mismatches)


def test_phantom_short_detected(state_dir):
    save_expected_positions(4, {"BTC/USD": 0.5, "DOT/USD": 40.0})
    result = check_position_consistency(4, {"BTC/USD": 0.5, "DOT/USD": -490.0})
    assert result.consistent is False
    assert any(m["type"] == "phantom_short" for m in result.mismatches)


def test_override_env_bypasses(state_dir, monkeypatch):
    save_expected_positions(4, {"BTC/USD": 0.5})
    monkeypatch.setenv("FIRE_SKIP_RECONCILIATION", "1")
    result = check_position_consistency(4, {"BTC/USD": 0.018, "ADA/USD": 175000.0})
    assert result.consistent is True
    assert "skipped" in result.details


def test_corrupt_state_file_passes(state_dir):
    path = state_dir / "expected_positions_acct4.json"
    path.write_text("not json{{{")
    result = check_position_consistency(4, {"BTC/USD": 0.5})
    assert result.consistent is True
    assert "corrupt" in result.details


def test_save_and_load_roundtrip(state_dir):
    positions = {"BTC/USD": 0.447206823, "LINK/USD": 3471.315346716}
    save_expected_positions(4, positions, portfolio_value=93280.84)

    path = state_dir / "expected_positions_acct4.json"
    state = json.loads(path.read_text())
    assert state["positions"] == positions
    assert state["portfolio_value"] == 93280.84
    assert "timestamp" in state


def test_daily_drift_check_waits_for_orders_queued_for_the_open(monkeypatch):
    """An evening filter rebalance saves post-trade targets while its orders
    wait for the open; the drift check must not compare against them yet
    (2026-11-30: a false "Jim Drift" on all 15 names)."""
    import logging
    from types import SimpleNamespace

    import execution.alpaca_broker as ab
    import execution.position_reconciliation as recon
    from scripts import filter_check as fc

    checked, notified = [], []

    class FakeBroker:
        def __init__(self, account):
            self.api = SimpleNamespace(list_orders=lambda status: ["queued"] if account == 1 else [])

        def get_position_map(self):
            return {}

    monkeypatch.setattr(ab, "AlpacaBroker", FakeBroker)
    monkeypatch.setattr(ab, "active_accounts", lambda: [1, 2])
    monkeypatch.setattr(recon, "check_position_consistency",
                        lambda acct, *a, **k: checked.append(acct) or ReconciliationResult(consistent=True, details=""))
    monkeypatch.setattr(fc, "notify", lambda *a: notified.append(a))
    monkeypatch.setattr(fc, "log", logging.getLogger("test.drift"))
    fc._daily_drift_check()
    assert checked == [2] and notified == []


def _wst_missing():
    return ReconciliationResult(consistent=False, details="raw", mismatches=[
        {"symbol": "WST", "type": "missing", "broker_qty": 0, "expected_qty": 8}])


def test_blocked_banner_says_trading_is_blocked_and_until_when(monkeypatch):
    import data.trading_dates as td
    import execution.scheduler_state as hb
    from execution.position_reconciliation import blocked_banner

    monkeypatch.setattr(td, "today_et", lambda: "2026-12-24")
    monkeypatch.setattr(hb, "preflight_target", lambda today: None)
    title, msg = blocked_banner(1, _wst_missing())
    assert title == "Jim: TRADING BLOCKED (acct 1)"
    assert msg == ("No trades until this is fixed, including the Jan 21 rebalance. "
                   "WST: Jim expects 8, Alpaca shows 0")

    # On the rebalance day itself it must name today, not next month.
    monkeypatch.setattr(td, "today_et", lambda: "2027-01-21")
    monkeypatch.setattr(hb, "preflight_target", lambda today: today)
    assert "Jan 21" in blocked_banner(1, _wst_missing())[1]


def test_blocked_banner_still_goes_out_without_a_date(monkeypatch):
    import execution.scheduler_state as hb
    from execution.position_reconciliation import blocked_banner

    def boom(today):
        raise RuntimeError("calendar unavailable")
    monkeypatch.setattr(hb, "preflight_target", boom)
    assert blocked_banner(1, _wst_missing())[1].startswith("No trades until this is fixed. WST")


def test_daily_drift_check_sends_the_blocked_banner(monkeypatch):
    import logging
    from types import SimpleNamespace

    import execution.alpaca_broker as ab
    import execution.position_reconciliation as recon
    from scripts import filter_check as fc

    notified = []

    class FakeBroker:
        def __init__(self, account):
            self.api = SimpleNamespace(list_orders=lambda status: [])

        def get_position_map(self):
            return {}

    monkeypatch.setattr(ab, "AlpacaBroker", FakeBroker)
    monkeypatch.setattr(ab, "active_accounts", lambda: [1])
    monkeypatch.setattr(recon, "check_position_consistency", lambda *a, **k: _wst_missing())
    monkeypatch.setattr(fc, "notify", lambda *a: notified.append(a))
    monkeypatch.setattr(fc, "log", logging.getLogger("test.drift"))
    fc._daily_drift_check()
    assert len(notified) == 1 and "TRADING BLOCKED" in notified[0][0]


def test_rebalance_blocked_by_a_mismatch_sends_the_same_banner(state_dir, monkeypatch):
    from unittest.mock import MagicMock

    import execution.notifications as notifications
    import execution.rebalance as rb

    save_expected_positions(1, {"WST": 8, "AMD": 1})
    broker = MagicMock(account=1)
    broker.get_portfolio_value.return_value = 96_000.0
    broker.get_position_map.return_value = {"AMD": 1.0}
    broker.get_corporate_actions.return_value = []
    sent = []
    monkeypatch.setattr(notifications, "notify_macos", lambda *a: sent.append(a))
    monkeypatch.setattr(rb, "require_validated", lambda account: None)

    result = rb.compute_rebalance(broker, "sm_filtered", risk_manager=MagicMock())
    assert result.position_mismatch and result.orders == []
    assert len(sent) == 1 and "TRADING BLOCKED" in sent[0][0] and "WST" in sent[0][1]
