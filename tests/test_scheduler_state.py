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


BAD = [{"name": "trade rehearsal", "ok": False, "detail": "WST: Jim expects 8, Alpaca shows 0"}]
FAR, EVE, TARGET = "2026-11-05", "2026-11-17", "2026-11-18"


def _step(prev, checks, today=FAR, target=TARGET, manual=False):
    """One scheduler fire: (banner, stored state)."""
    notice, notified = st.next_notice(prev, target, checks, today, manual=manual)
    return notice, st.write_preflight(target, "2026-11-17", checks, False, notified, manual=manual)


def test_a_block_is_reported_once_on_the_second_look_and_when_it_clears():
    assert st.evaluate(OK) == "ok" and st.evaluate(BAD) == "fail"
    n, s = _step(None, OK);  assert n is None                 # mid-cycle passes are silent
    n, s = _step(s, BAD);    assert n is None                 # could be Wi-Fi: look again
    assert st.recheck_due(s, TARGET, False)                   # ...on the next fire, not in 3h
    n, s = _step(s, BAD);    assert n == "blocked"
    assert not st.recheck_due(s, TARGET, False)
    n, s = _step(s, BAD);    assert n is None                 # said once
    n, s = _step(s, BAD, target="2026-12-18"); assert n is None   # a new cycle is not news
    n, s = _step(s, OK);     assert n == "cleared"
    n, s = _step(s, OK);     assert n is None


def test_one_failure_after_a_gap_is_not_confirmation():
    """Lid closed right after a failure, reopened days later without Wi-Fi."""
    _, s = _step(None, BAD)
    s["checked_at"] = (datetime.now(timezone.utc) - timedelta(days=2)).isoformat()
    assert _step(s, BAD)[0] is None


def test_a_different_failure_gets_its_own_banner():
    cache = [{"name": "price caches current", "ok": False, "detail": "x"}]
    _, s = _step(None, cache)
    n, s = _step(s, cache);  assert n == "blocked"
    n, s = _step(s, BAD);    assert n is None and st.recheck_due(s, TARGET, False)
    n, s = _step(s, BAD);    assert n == "blocked"


def test_eve_all_clear_goes_out_once_and_a_manual_run_does_not_use_it_up():
    n, s = _step(None, OK, today=EVE, manual=True);  assert n is None
    n, s = _step(s, OK, today=EVE);                  assert n == "eve_ok"
    n, s = _step(s, OK, today=EVE);                  assert n is None
    n, s = _step(s, OK, today=EVE, target="2026-12-18"); assert n is None   # not that one's eve


def test_window_start_is_the_one_definition_of_the_window():
    assert st.preflight_window_start("2026-11-18") == "2026-11-14"   # Wed target: from the Saturday
    assert st.preflight_window_start("2026-12-18") == "2026-12-16"   # Fri target: from Wednesday
    assert st.preflight_window_start("2026-11-27") == "2026-11-24"   # Thanksgiving inside the window
    for day in pd.date_range("2026-11-10", "2026-11-19").strftime("%Y-%m-%d"):
        assert (st.upcoming_rebalance(day) == "2026-11-18") == ("2026-11-14" <= day <= "2026-11-18"), day


def test_preflight_always_has_a_target(monkeypatch):
    _journal(monkeypatch, [])
    assert st.preflight_target("2026-11-18") == "2026-11-18"
    assert st.preflight_target("2026-11-05") == "2026-11-18"    # mid-cycle: a flip can come any day
    _journal(monkeypatch, [{"account": 1, "timestamp": "2026-11-18T19:50:00+00:00"}])
    assert st.preflight_target("2026-11-18") == "2026-12-18"    # traded: on to the next


def test_only_a_verdict_since_the_previous_session_is_current(monkeypatch):
    _journal(monkeypatch, [])
    pf = st.write_preflight("2026-11-18", "2026-11-17", OK, grid_bar_present=False, notified_status=None)
    pf["checked_at"] = "2026-11-06T21:30:00+00:00"        # Friday
    assert st.preflight_is_current(pf, "2026-11-08")      # Sunday
    assert st.preflight_is_current(pf, "2026-11-09")      # Monday
    assert not st.preflight_is_current(pf, "2026-11-10")  # Tuesday: lid was closed on Monday
    pf["checked_at"] = "2026-11-18T14:00:00+00:00"
    assert st.preflight_is_current(pf, "2026-11-18")
    _journal(monkeypatch, [{"account": 1, "timestamp": "2026-11-18T19:50:00+00:00"}])
    assert not st.preflight_is_current(pf, "2026-11-18")  # that rebalance traded
    assert not st.preflight_is_current(None, "2026-11-16")


def test_recheck_when_grid_bar_lands_or_check_is_old():
    ok = [{"name": "a", "ok": True, "detail": ""}]
    prev = st.write_preflight("2026-11-18", "2026-11-17", ok, grid_bar_present=False, notified_status="ok")
    assert not st.recheck_due(prev, "2026-11-18", grid_bar_present=False)
    assert st.recheck_due(prev, "2026-11-18", grid_bar_present=True)
    prev["checked_at"] = (datetime.now(timezone.utc) - timedelta(seconds=st.PREFLIGHT_RECHECK_S + 1)).isoformat()
    assert st.recheck_due(prev, "2026-11-18", grid_bar_present=False)
