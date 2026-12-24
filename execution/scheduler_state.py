"""Scheduler heartbeat + pre-flight state (2026-10-20).

Two silent-failure modes bit the scheduled rebalance in its first month:
a closed lid at the only fire minute (09-21) and a price cache that
couldn't show the grid bar (10-20). Both looked like health on the Ops
panel — "last run 28d ago, success" — because the panel only knew about
trades. These files make the scheduler's *decisions* visible:

- heartbeat: written on every cron fire (144/day), including crashes.
  Stale (> HEARTBEAT_STALE_S) = cron isn't running the script.
- pre-flight: every day, every ~3h, the scheduler rehearses the whole trade
  up to the point of sending orders and records the verdict. Until
  2026-12-24 it ran only on the two sessions before a scheduled rebalance,
  but a SPY flip can come on any day: WST blocked A1 from 12-18 and a flip
  hit the block on 12-23. `next_notice` decides what is worth a banner.
"""

import json
import os
import subprocess
from datetime import datetime, timezone
from pathlib import Path

STATE_DIR = Path(__file__).resolve().parent.parent / "data" / "risk_state"
HEARTBEAT_PATH = STATE_DIR / "scheduler_heartbeat.json"
PREFLIGHT_PATH = STATE_DIR / "preflight_state.json"
HEARTBEAT_STALE_S = 1800        # three missed 10-minute fires
PREFLIGHT_LOOKAHEAD_SESSIONS = 2
PREFLIGHT_RECHECK_S = 3 * 3600


def _now() -> str:
    return datetime.now(timezone.utc).isoformat()


def _write(path: Path, payload: dict) -> None:
    STATE_DIR.mkdir(parents=True, exist_ok=True)
    tmp = path.with_suffix(".tmp")
    tmp.write_text(json.dumps(payload, indent=2) + "\n")
    os.replace(tmp, path)


def _read(path: Path) -> dict | None:
    try:
        return json.loads(path.read_text())
    except (FileNotFoundError, json.JSONDecodeError):
        return None


# ---------------------------------------------------------------- heartbeat
def write_heartbeat(decision: str, reason: str, **extra) -> None:
    _write(HEARTBEAT_PATH, {"fired_at": _now(), "decision": decision, "reason": reason, **extra})


def read_heartbeat() -> dict | None:
    hb = _read(HEARTBEAT_PATH)
    if hb is None:
        return None
    try:
        age = (datetime.now(timezone.utc) - datetime.fromisoformat(hb["fired_at"])).total_seconds()
    except (KeyError, ValueError):
        age = None
    hb["age_s"] = None if age is None else round(age)
    hb["stale"] = age is None or age > HEARTBEAT_STALE_S
    return hb


# ---------------------------------------------------------------- pre-flight
def preflight_window_start(target: str, lookahead: int = PREFLIGHT_LOOKAHEAD_SESSIONS) -> str:
    """First calendar day of the run-up to `target`: the day after the session
    `lookahead + 1` sessions before it. For a Wednesday rebalance that is the
    Saturday before — weekend fires count."""
    import pandas as pd
    from data.trading_dates import NYSE_HOLIDAYS

    sessions = pd.bdate_range(end=target, periods=lookahead + 2, freq="C", holidays=NYSE_HOLIDAYS)
    return (sessions[0] + pd.Timedelta(days=1)).strftime("%Y-%m-%d")


def upcoming_rebalance(today: str, lookahead: int = PREFLIGHT_LOOKAHEAD_SESSIONS) -> str | None:
    """Next live rebalance date if it is today or within `lookahead` sessions.
    This window is when an all-clear is worth a banner (`next_notice`)."""
    from data.trading_dates import next_live_rebalance_date, live_rebalance_dates

    if today in live_rebalance_dates(today):
        return today
    nxt = next_live_rebalance_date(today)
    return nxt if today >= preflight_window_start(nxt, lookahead) else None


def preflight_target(today: str) -> str:
    """The next scheduled rebalance that hasn't traded yet: today's, or the
    one after."""
    from data.trading_dates import live_rebalance_dates, next_live_rebalance_date, previous_session
    from execution.rebalance_log import last_rebalance_after

    if today in live_rebalance_dates(today) and not last_rebalance_after(1, previous_session(today)):
        return today
    return next_live_rebalance_date(today)


def preflight_is_current(pf: dict | None, today: str) -> bool:
    """Does the stored verdict speak for today? Only for the coming rebalance,
    and only if taken since the previous session: after days with the lid
    closed, an old "all OK" must not read as one."""
    from data.trading_dates import previous_session, utc_ts_to_et_date

    if not pf or pf.get("target") != preflight_target(today):
        return False
    try:
        checked = utc_ts_to_et_date(datetime.fromisoformat(pf["checked_at"]).timestamp())
    except (KeyError, ValueError):
        return False
    return checked >= previous_session(today)


def crontab_has(marker: str) -> bool:
    try:
        out = subprocess.run(["crontab", "-l"], capture_output=True, text=True, timeout=5)
        return out.returncode == 0 and marker in out.stdout
    except Exception:
        return False


def evaluate(checks: list[dict]) -> str:
    """'ok' if every check passed, else 'fail'. checks: [{name, ok, detail}]."""
    return "ok" if all(c["ok"] for c in checks) else "fail"


def _age_s(state: dict | None) -> float:
    try:
        return (datetime.now(timezone.utc) - datetime.fromisoformat(state["checked_at"])).total_seconds()
    except (KeyError, TypeError, ValueError):
        return float("inf")


def _problem(checks: list[dict]) -> str:
    """'' if every check passed, else which ones failed."""
    failed = [c["name"] for c in checks if not c["ok"]]
    return "fail: " + ", ".join(failed) if failed else ""


def next_notice(previous: dict | None, target: str, checks: list[dict], today: str,
                manual: bool = False) -> tuple[str | None, str | None]:
    """(banner to send, notified_status to store). Banners:

    - "blocked": the same checks failed twice in a row, one fire apart. Once
      is often a laptop that woke before its Wi-Fi did. Each new set of
      failures gets its own banner.
    - "cleared": passes again after a "blocked" banner.
    - "eve_ok": the first pass in the run-up to a rebalance. Other passes stay
      silent, and a manual run never uses this one up.
    """
    prev = previous or {}
    notified = prev.get("notified_status")
    if notified == "ok" and prev.get("target") != target:
        notified = None
    problem = _problem(checks)
    if problem:
        confirmed = _problem(prev.get("checks", [])) == problem and _age_s(prev) < HEARTBEAT_STALE_S
        if confirmed and notified != problem and not manual:
            return "blocked", problem
        return None, notified
    if (notified or "").startswith("fail"):
        return "cleared", None
    if notified != "ok" and not manual and upcoming_rebalance(today) == target:
        return "eve_ok", "ok"
    return None, notified


def recheck_due(previous: dict | None, target: str, grid_bar_present: bool) -> bool:
    """Re-run when the target is new, the last check is old, the grid bar has
    since landed in the cache (the strongest check only runs then), or a
    failure still needs its second look (`next_notice`)."""
    if previous is None or previous.get("target") != target:
        return True
    if previous.get("grid_bar_present") != grid_bar_present:
        return True
    problem = _problem(previous.get("checks", []))
    if problem and previous.get("notified_status") != problem:
        return True
    return _age_s(previous) > PREFLIGHT_RECHECK_S


def write_preflight(target: str, grid: str, checks: list[dict], grid_bar_present: bool,
                    notified_status: str | None, manual: bool = False) -> dict:
    state = {
        "target": target, "grid": grid, "checked_at": _now(), "status": evaluate(checks),
        "checks": checks, "grid_bar_present": grid_bar_present, "notified_status": notified_status,
        "manual": manual,
    }
    _write(PREFLIGHT_PATH, state)
    return state


def read_preflight() -> dict | None:
    return _read(PREFLIGHT_PATH)
