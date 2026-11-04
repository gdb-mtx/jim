"""Scheduler heartbeat + pre-flight state (2026-10-20).

Two silent-failure modes bit the scheduled rebalance in its first month:
a closed lid at the only fire minute (09-21) and a price cache that
couldn't show the grid bar (10-20). Both looked like health on the Ops
panel — "last run 28d ago, success" — because the panel only knew about
trades. These files make the scheduler's *decisions* visible:

- heartbeat: written on every cron fire (144/day), including crashes.
  Stale (> HEARTBEAT_STALE_S) = cron isn't running the script.
- pre-flight: on the two sessions before a rebalance date the scheduler
  checks the whole chain (validation gate, caches current, ranking dated
  on the grid bar, broker reachable, crontab entry) and records the
  verdict; a change of verdict notifies. The day-before check is the one
  that catches the recurring classes while there is still time to fix.
  A stored verdict is current only inside its target's window and until
  that rebalance trades (`preflight_is_current`). `--preflight` runs are
  marked manual and never silence the scheduler's first notification.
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
    """First calendar day the automatic pre-flight runs for `target`: the day
    after the session `lookahead + 1` sessions before it. For a Wednesday
    rebalance that is the Saturday before — weekend fires count."""
    import pandas as pd
    from data.trading_dates import NYSE_HOLIDAYS

    sessions = pd.bdate_range(end=target, periods=lookahead + 2, freq="C", holidays=NYSE_HOLIDAYS)
    return (sessions[0] + pd.Timedelta(days=1)).strftime("%Y-%m-%d")


def upcoming_rebalance(today: str, lookahead: int = PREFLIGHT_LOOKAHEAD_SESSIONS) -> str | None:
    """Next live rebalance date if it is today or within `lookahead` sessions."""
    from data.trading_dates import next_live_rebalance_date, live_rebalance_dates

    if today in live_rebalance_dates(today):
        return today
    nxt = next_live_rebalance_date(today)
    return nxt if today >= preflight_window_start(nxt, lookahead) else None


def preflight_target(today: str) -> str | None:
    """The rebalance the scheduler pre-flights today, if any — never one that
    has already traded."""
    from data.trading_dates import previous_session
    from execution.rebalance_log import last_rebalance_after

    target = upcoming_rebalance(today)
    if target == today and last_rebalance_after(1, previous_session(today)):
        return None
    return target


def preflight_is_current(pf: dict | None, today: str) -> bool:
    """Does a stored verdict speak for the coming rebalance? Only when it was
    taken inside that target's window and the rebalance hasn't traded yet.
    An early manual run (10-20's for 11-18) or last cycle's verdict is
    history: it must not read as current, nor keep Ops amber for a month."""
    from data.trading_dates import utc_ts_to_et_date
    from execution.rebalance_log import last_rebalance_after

    if not pf or pf.get("target", "") < today:
        return False
    try:
        checked = utc_ts_to_et_date(datetime.fromisoformat(pf["checked_at"]).timestamp())
    except (KeyError, ValueError):
        return False
    if checked < preflight_window_start(pf["target"]):
        return False
    return pf["target"] > today or last_rebalance_after(1, pf["grid"]) is None


def crontab_has(marker: str) -> bool:
    try:
        out = subprocess.run(["crontab", "-l"], capture_output=True, text=True, timeout=5)
        return out.returncode == 0 and marker in out.stdout
    except Exception:
        return False


def evaluate(checks: list[dict]) -> str:
    """'ok' if every check passed, else 'fail'. checks: [{name, ok, detail}]."""
    return "ok" if all(c["ok"] for c in checks) else "fail"


def should_notify(previous: dict | None, target: str, status: str) -> bool:
    """Notify on the first scheduled verdict for a target and on every change
    after. A manual run's verdict doesn't count as the first: 10-20's manual
    run for 11-18 would otherwise have kept the scheduler's OK silent."""
    if previous is None or previous.get("target") != target or previous.get("manual"):
        return True
    return previous.get("notified_status") != status


def recheck_due(previous: dict | None, target: str, grid_bar_present: bool) -> bool:
    """Re-run when the target is new, the last check is old, or the grid bar
    has since landed in the cache (the strongest check only runs then)."""
    if previous is None or previous.get("target") != target:
        return True
    if previous.get("grid_bar_present") != grid_bar_present:
        return True
    try:
        age = (datetime.now(timezone.utc) - datetime.fromisoformat(previous["checked_at"])).total_seconds()
    except (KeyError, ValueError):
        return True
    return age > PREFLIGHT_RECHECK_S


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
