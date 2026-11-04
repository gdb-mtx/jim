"""Heartbeat + pre-flight state (execution/scheduler_state.py, 2026-10-20)."""

from datetime import datetime, timedelta, timezone

import pandas as pd
import pytest

from execution import scheduler_state as st

OK = [{"name": "a", "ok": True, "detail": ""}]


def _journal(monkeypatch, entries):
    import execution.rebalance_log as rl
    monkeypatch.setattr(rl, "get_recent_rebalances", lambda limit=300: entries)


@pytest.fixture(autouse=True)
def _isolate(tmp_path, monkeypatch):
    monkeypatch.setattr(st, "STATE_DIR", tmp_path)
    monkeypatch.setattr(st, "HEARTBEAT_PATH", tmp_path / "hb.json")
    monkeypatch.setattr(st, "PREFLIGHT_PATH", tmp_path / "pf.json")


def test_heartbeat_roundtrip_and_staleness(monkeypatch):
    assert st.read_heartbeat() is None
    st.write_heartbeat("not_due", "next 2026-11-18", next_rebalance="2026-11-18")
    hb = st.read_heartbeat()
    assert hb["decision"] == "not_due" and hb["stale"] is False and hb["age_s"] < 5
    old = (datetime.now(timezone.utc) - timedelta(seconds=st.HEARTBEAT_STALE_S + 60)).isoformat()
    st._write(st.HEARTBEAT_PATH, {"fired_at": old, "decision": "not_due", "reason": ""})
    assert st.read_heartbeat()["stale"] is True


def test_upcoming_rebalance_window():
    assert st.upcoming_rebalance("2026-11-18") == "2026-11-18"     # the day
    assert st.upcoming_rebalance("2026-11-17") == "2026-11-18"     # eve
    assert st.upcoming_rebalance("2026-11-16") == "2026-11-18"     # two sessions out
    assert st.upcoming_rebalance("2026-11-13") is None             # three sessions out (Fri -> Wed)
    assert st.upcoming_rebalance("2026-11-19") is None             # just after


def test_evaluate_and_notify_policy():
    ok = [{"name": "a", "ok": True, "detail": ""}]
    bad = [{"name": "a", "ok": True, "detail": ""}, {"name": "b", "ok": False, "detail": "x"}]
    assert st.evaluate(ok) == "ok" and st.evaluate(bad) == "fail"
    assert st.should_notify(None, "2026-11-18", "ok")
    prev = st.write_preflight("2026-11-18", "2026-11-17", ok, grid_bar_present=False, notified_status="ok")
    assert not st.should_notify(prev, "2026-11-18", "ok")          # same verdict, no repeat
    assert st.should_notify(prev, "2026-11-18", "fail")            # verdict changed
    assert st.should_notify(prev, "2026-12-18", "ok")              # new target


def test_manual_verdict_does_not_silence_the_scheduler():
    """10-20's manual run for 11-18 recorded notified=ok; the scheduler's
    first OK in the window must still ping (2026-11-04)."""
    prev = st.write_preflight("2026-11-18", "2026-11-17", OK, grid_bar_present=False,
                              notified_status="ok", manual=True)
    assert st.should_notify(prev, "2026-11-18", "ok")


def test_window_start_is_the_one_definition_of_the_window():
    assert st.preflight_window_start("2026-11-18") == "2026-11-14"   # Wed target: from the Saturday
    assert st.preflight_window_start("2026-12-18") == "2026-12-16"   # Fri target: from Wednesday
    assert st.preflight_window_start("2026-11-27") == "2026-11-24"   # Thanksgiving inside the window
    for day in pd.date_range("2026-11-10", "2026-11-19").strftime("%Y-%m-%d"):
        assert (st.upcoming_rebalance(day) == "2026-11-18") == ("2026-11-14" <= day <= "2026-11-18"), day


def test_preflight_target_skips_a_traded_rebalance(monkeypatch):
    _journal(monkeypatch, [])
    assert st.preflight_target("2026-11-18") == "2026-11-18"
    assert st.preflight_target("2026-11-12") is None
    _journal(monkeypatch, [{"account": 1, "timestamp": "2026-11-18T19:50:00+00:00"}])
    assert st.preflight_target("2026-11-18") is None


def test_only_an_in_window_verdict_for_an_untraded_rebalance_is_current(monkeypatch):
    _journal(monkeypatch, [])
    pf = st.write_preflight("2026-11-18", "2026-11-17", OK, grid_bar_present=False, notified_status="ok")
    pf["checked_at"] = "2026-10-20T20:27:24+00:00"        # 10-20's manual run, before the window
    assert not st.preflight_is_current(pf, "2026-11-04")
    pf["checked_at"] = "2026-11-16T14:00:00+00:00"        # inside the window
    assert st.preflight_is_current(pf, "2026-11-16")
    assert st.preflight_is_current(pf, "2026-11-18")      # rebalance day, not yet traded
    _journal(monkeypatch, [{"account": 1, "timestamp": "2026-11-18T19:50:00+00:00"}])
    assert not st.preflight_is_current(pf, "2026-11-18")  # traded: history now
    assert not st.preflight_is_current(pf, "2026-11-19")  # past target
    assert not st.preflight_is_current(None, "2026-11-16")


def test_recheck_when_grid_bar_lands_or_check_is_old():
    ok = [{"name": "a", "ok": True, "detail": ""}]
    prev = st.write_preflight("2026-11-18", "2026-11-17", ok, grid_bar_present=False, notified_status="ok")
    assert not st.recheck_due(prev, "2026-11-18", grid_bar_present=False)
    assert st.recheck_due(prev, "2026-11-18", grid_bar_present=True)
    prev["checked_at"] = (datetime.now(timezone.utc) - timedelta(seconds=st.PREFLIGHT_RECHECK_S + 1)).isoformat()
    assert st.recheck_due(prev, "2026-11-18", grid_bar_present=False)
