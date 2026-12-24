"""The dress rehearsal: `rebalance_account(dry_run=True)` walks the live path up
to the orders, and the daily pre-flight reports what it finds (2026-12-24)."""

from types import SimpleNamespace
from unittest.mock import MagicMock

import pytest

import execution.position_reconciliation as recon
import execution.rebalance as rb
import execution.rebalance_runner as rr
from execution import scheduler_state as hb
from execution.alpaca_broker import AlpacaUnreachable
from scripts import scheduled_rebalance as sr


@pytest.fixture
def runner(monkeypatch):
    """A1's runner with a fake broker. `sent` records everything that leaves."""
    broker = MagicMock(account=1)
    broker.get_portfolio_value.return_value = 96_000.0
    broker.get_position_map.return_value = {"WST": 8.0}
    broker.get_corporate_actions.return_value = []
    broker.get_latest_prices.side_effect = lambda syms: {s: 100.0 for s in syms}
    broker.check_tradeable.side_effect = set
    broker.api.list_orders.return_value = []
    sent = SimpleNamespace(orders=[], banners=[], writes=[])
    monkeypatch.setattr(rr, "AlpacaBroker", lambda account: broker)
    monkeypatch.setattr(rr, "RiskManager", lambda account: MagicMock(halted=False))
    monkeypatch.setattr(rr, "require_validated", lambda a: None)
    monkeypatch.setattr(rb, "require_validated", lambda a: None)
    monkeypatch.setattr(rb, "compute_drawdown", lambda *a: SimpleNamespace(drawdown=0, equity_peak=1, alert_active=False))
    monkeypatch.setattr(rb, "get_current_signals", lambda *a, stages_out, **k: (
        stages_out.update(signal_asof="2026-12-17"), {"WST": 0.05, "AMD": 0.05})[1])
    monkeypatch.setattr(rb, "PORTFOLIOS", {})
    monkeypatch.setattr(rr, "execute_rebalance", lambda b, r: sent.orders.extend(r.orders) or [{"status": "ok"}] * len(r.orders))
    monkeypatch.setattr(rr, "log_rebalance", lambda **k: sent.writes.append("journal"))
    monkeypatch.setattr(rr, "take_snapshot", lambda a: sent.writes.append("snapshot"))
    monkeypatch.setattr(rr, "notify_macos", lambda *a: sent.banners.append(a))
    recon.save_expected_positions(1, {"WST": 8})
    monkeypatch.setattr(recon, "save_expected_positions", lambda *a: sent.writes.append("expected"))
    return SimpleNamespace(broker=broker, sent=sent, monkeypatch=monkeypatch)


def test_dry_run_reaches_the_orders_and_sends_nothing(runner):
    runner.monkeypatch.setattr(rr, "file_rebalance_lock", lambda a: pytest.fail("a rehearsal must not hold the lock"))
    r = rr.rebalance_account(1, source="test", dry_run=True)
    assert (r["status"], r["would"], r["orders"], r["signal_asof"]) == ("dry_run", "executed", 2, "2026-12-17")
    assert runner.sent == SimpleNamespace(orders=[], banners=[], writes=[])


def test_live_run_sends_exactly_what_the_rehearsal_counted(runner):
    rehearsed = rr.rebalance_account(1, source="test", dry_run=True)["orders"]
    r = rr.rebalance_account(1, source="test")
    assert r["status"] == "executed" and len(runner.sent.orders) == rehearsed
    assert runner.sent.writes == ["journal", "snapshot", "expected"]


def test_the_wst_block_shows_up_in_a_rehearsal(runner):
    runner.broker.get_position_map.return_value = {}          # the broker client hides WST
    r = rr.rebalance_account(1, source="test", dry_run=True)
    assert r["would"] == "position_mismatch" and r["reason"] == "WST: Jim expects 8, Alpaca shows 0"
    assert runner.sent.banners == []                          # the pre-flight decides what to send
    assert rr.rebalance_account(1, source="test")["status"] == "position_mismatch"
    assert "TRADING BLOCKED" in runner.sent.banners[0][0] and runner.sent.orders == []


def test_a_network_failure_is_not_called_a_lock(runner):
    runner.broker.get_portfolio_value.side_effect = AlpacaUnreachable("Alpaca unreachable")
    r = rr.rebalance_account(1, source="test")
    assert r["status"] == "error" and "Alpaca unreachable" in r["error"]


@pytest.fixture
def preflight(runner, tmp_path, monkeypatch):
    """The scheduler's pre-flight around that runner, state in a temp dir."""
    import data.trading_dates as td
    monkeypatch.setattr(hb, "STATE_DIR", tmp_path)
    monkeypatch.setattr(hb, "PREFLIGHT_PATH", tmp_path / "pf.json")
    monkeypatch.setattr(hb, "preflight_target", lambda today: "2027-01-21")
    monkeypatch.setattr(hb, "crontab_has", lambda m: True)
    monkeypatch.setattr(sr, "AlpacaBroker", lambda account: runner.broker)
    monkeypatch.setattr(sr, "cache_has_bar", lambda d: False)
    monkeypatch.setattr(sr.pd, "read_parquet", lambda p: sr.pd.DataFrame(index=sr.pd.DatetimeIndex(["2026-12-28"])))
    monkeypatch.setattr(td, "last_completed_session", lambda: "2026-12-28")
    banners = []
    monkeypatch.setattr(sr, "notify_macos", lambda *a: banners.append(a))

    def fire():
        decision = {}
        sr.maybe_preflight("2026-12-29", decision)
        return decision
    return SimpleNamespace(fire=fire, banners=banners, runner=runner)


def test_a_block_mid_cycle_is_announced_with_its_reason(preflight):
    """What would have happened on 12-18, five days before the flip."""
    preflight.runner.broker.get_position_map.return_value = {}
    preflight.fire(); assert preflight.banners == []
    preflight.fire()
    (title, msg), = preflight.banners
    assert title == "Jim: TRADING BLOCKED (acct 1)"
    assert msg == "No trades until this is fixed, including the Jan 21 rebalance. WST: Jim expects 8, Alpaca shows 0"
    preflight.fire(); assert len(preflight.banners) == 1


def test_a_healthy_day_is_silent_and_recorded(preflight):
    preflight.fire()
    pf = hb.read_preflight()
    assert preflight.banners == [] and pf["status"] == "ok"
    assert "2 orders ready, none sent" in next(c["detail"] for c in pf["checks"] if c["name"] == "trade rehearsal")


def test_the_rehearsal_waits_for_queued_orders(preflight):
    """After an evening flip the broker still shows pre-trade shares."""
    preflight.runner.broker.get_position_map.return_value = {}
    preflight.runner.broker.api.list_orders.return_value = ["queued"] * 15
    assert preflight.fire() == {"preflight_waiting": 15} and preflight.fire() == {"preflight_waiting": 15}
    assert preflight.banners == [] and hb.read_preflight() is None


def test_an_expired_validation_blocks_the_rehearsal_too(preflight, monkeypatch):
    from execution.validation_gate import ValidationGateError

    def expired(account):
        raise ValidationGateError("Account 1 validation expired 2027-02-28", detail={})
    monkeypatch.setattr(rr, "require_validated", expired)
    preflight.fire(); preflight.fire()
    assert "validation expired 2027-02-28" in preflight.banners[0][1]


def test_late_price_data_is_a_warning_not_a_block(preflight, monkeypatch):
    monkeypatch.setattr(sr.pd, "read_parquet", lambda p: sr.pd.DataFrame(index=sr.pd.DatetimeIndex(["2026-12-22"])))
    preflight.fire(); preflight.fire()
    assert preflight.banners[0][0] == "Jim Pre-flight — ATTENTION"
