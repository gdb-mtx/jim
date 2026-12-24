"""Scheduled A1/A2 rebalance — every 21 trading days on the live calendar,
unattended. Replaces the manual "preview → execute at 3 PM ET" click
(2026-09-09; the manual cycle slipped 8 days in August and A2 missed a
cycle outright).

Fired by cron every 10 minutes with `--if-due` (the daily_crypto_rebalance
pattern): each fire decides for itself whether a rebalance is due and exits
silently otherwise, which makes the schedule timezone-immune and
sleep-tolerant. Every 10 minutes, not hourly: on 2026-09-21 the single
15:10 ET fire fell inside a 13-minute closed-lid nap and the day was lost
(cron never catches up a missed minute). Six chances inside the window now.

Due, per account, when all of:
  1. Today is a live rebalance date on the NYSE calendar (every 21 sessions
     from REBALANCE_ANCHOR — data/trading_dates.live_rebalance_dates), or
     within CATCHUP_DAYS after one (a missed fire trades the same ranking
     a day or two late rather than 21 days late). Pure calendar: no price
     cache is read here. Until 2026-10-20 the due-check read the S&P cache
     through download_sp500_prices(), whose 24h TTL expired at ~15:31 every
     day — so the 10-minute cron re-downloaded pre-close, the unsettled-row
     guard dropped that day's bar, and the next rebalance day's grid bar
     was never in the cache ("not due" on 10-20; HISTORY.md).
  2. No rebalance is journaled for the account after that date's grid bar
     (the session before it) — manual, filter-monitor or scheduled all count.
  3. The market is open and closes within TRADE_WINDOW_MIN (15:00-16:00 ET
     on normal days, 12:00-13:00 ET on early closes). `--force` skips this
     check.

Before trading, the S&P cache must hold the grid bar (read directly, no
refresh path); if it doesn't, one forced refresh is attempted inside the
window. The runner then refuses to execute unless the ranking's as-of
date is exactly that grid bar (`require_signal_asof`), so a stale cache
can never put a month-old book on.

Usage:
  uv run python3 scripts/scheduled_rebalance.py --if-due            # cron mode
  uv run python3 scripts/scheduled_rebalance.py --dry-run           # report due-ness and rehearse, trade nothing
  uv run python3 scripts/scheduled_rebalance.py --preflight         # rehearse a trade now, sending nothing
  uv run python3 scripts/scheduled_rebalance.py --force --account 1 # rebalance now, off-schedule
"""

import argparse
import logging
import sys
import time
import traceback
from datetime import datetime
from pathlib import Path

import pandas as pd

PROJECT_ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(PROJECT_ROOT))

from data.trading_dates import ET, live_rebalance_dates, next_live_rebalance_date, previous_session, today_et  # noqa: E402
from execution.alpaca_broker import ACCOUNT_INFO, AlpacaBroker, active_accounts  # noqa: E402
from execution.notifications import notify_macos  # noqa: E402
from execution.position_reconciliation import blocked_banner  # noqa: E402
from execution.rebalance_log import last_rebalance_after  # noqa: E402
from execution.rebalance_runner import rebalance_account  # noqa: E402
from execution import scheduler_state as hb  # noqa: E402

LOG_FILE = PROJECT_ROOT / "data" / "scheduled_rebalance.log"
SOURCE = "scheduled_rebalance"
CATCHUP_DAYS = 7
TRADE_WINDOW_MIN = 75
TRADED = ("executed", "no_trades")  # the account ends up where it should be

logging.basicConfig(
    level=logging.INFO,
    format="%(asctime)s [%(levelname)s] %(message)s",
    handlers=[logging.StreamHandler(), logging.FileHandler(LOG_FILE)],
)
logging.Formatter.converter = time.gmtime
log = logging.getLogger("fire.scheduled_rebalance")


def expected_rebalance(today: str) -> tuple[str, str] | None:
    """(live rebalance date, its grid bar) if a rebalance is scheduled for
    `today` or was within the last CATCHUP_DAYS; else None. Calendar only."""
    dates = live_rebalance_dates(today)
    if not dates:
        return None
    d = dates[-1]
    if (pd.Timestamp(today) - pd.Timestamp(d)).days > CATCHUP_DAYS:
        return None
    return d, previous_session(d)


def is_due(account: int, today: str) -> tuple[bool, str]:
    exp = expected_rebalance(today)
    if exp is None:
        return False, "no rebalance date today or within the catch-up window"
    d, grid = exp
    done = last_rebalance_after(account, grid)
    if done:
        return False, f"already rebalanced {done[:16]} (after grid {grid})"
    late = (pd.Timestamp(today) - pd.Timestamp(d)).days
    return True, f"rebalance date {d}, grid {grid}" + (f" — {late}d late (catch-up)" if late else "")


def cache_has_bar(date: str) -> bool:
    """Does the S&P cache hold `date`? Direct parquet read — never the refresh path."""
    idx = pd.read_parquet(PROJECT_ROOT / "data" / "raw" / "sp500_prices.parquet").index
    return pd.Timestamp(date) in idx


def in_trade_window(broker: AlpacaBroker) -> tuple[bool, str]:
    clock = broker.api.get_clock()
    if not clock.is_open:
        return False, "market closed"
    mins = (pd.Timestamp(clock.next_close) - pd.Timestamp(clock.timestamp)).total_seconds() / 60
    if mins > TRADE_WINDOW_MIN:
        return False, f"{mins:.0f} min to close — waiting for the last-hour fire"
    return True, f"{mins:.0f} min to close"


def run_preflight(target: str, grid: str) -> list[dict]:
    """Could Jim trade right now? Each check never raises. `blocks` marks the
    ones that would stop a trade, as opposed to dull it."""
    import pandas as pd
    from data.trading_dates import last_completed_session
    checks: list[dict] = []

    def add(name, fn, blocks=True):
        try:
            ok, detail = fn()
        except Exception as e:
            ok, detail = False, f"{type(e).__name__}: {e}"[:160]
        checks.append({"name": name, "ok": bool(ok), "detail": detail, "blocks": blocks})

    def caches():
        from data.trading_dates import previous_session
        need = last_completed_session()
        # CBOE publishes the day's VIX close hours after Alpaca settles bars;
        # a one-session VIX lag is harmless to the 35/45 regime thresholds.
        floors = {"sp500_prices": need, "spy_filter": need, "vix": previous_session(need)}
        missing = []
        for f, floor in floors.items():
            idx = pd.read_parquet(PROJECT_ROOT / "data" / "raw" / f"{f}.parquet").index
            if idx[-1] < pd.Timestamp(floor):
                missing.append(f"{f} ends {idx[-1].date()} (need {floor})")
        return (not missing), (f"S&P/SPY hold {need}" if not missing else "; ".join(missing))
    add("price caches current", caches, blocks=False)

    def rehearsal():  # validation gate, broker, halt, positions, prices, ranking, sizing
        # The scheduled rebalance also demands the grid bar's ranking, which
        # only exists once that session has closed. A flip never does.
        settled = grid <= last_completed_session()
        r = rebalance_account(1, source="preflight", dry_run=True, log=log,
                              require_signal_asof=grid if settled else None)
        if r["would"] not in TRADED:
            return False, (r.get("reason") or r.get("error") or r["would"])[:160]
        return True, f"{r['orders']} orders ready, none sent; ranking as of {r['signal_asof']}"
    add("trade rehearsal", rehearsal)

    def crontab():
        gone = [m for m in ("cron_scheduled_rebalance", "cron_filter_check.sh spy") if not hb.crontab_has(m)]
        return not gone, f"missing from crontab: {', '.join(gone)}" if gone else "rebalance and SPY filter present"
    add("crontab entries", crontab)
    return checks


def warm_caches_after_close(decision: dict) -> None:
    """First fire after the close refreshes the equity caches (S&P panel, SPY,
    VIX) so they hold today's session within ~10 minutes of 16:05 ET.
    Before this (2026-10-20 evening) the only warm was the filter cron's
    20:00-local fire: a dashboard preview in between hit the 4.5-min
    refresh inline, and the pre-flight on a rebalance eve would have
    flagged "caches don't hold today" at 16:10 and cleared at 20:10 — a
    false alarm every cycle. Cheap when nothing is needed (one parquet
    index read); weekends/holidays resolve to the previous session."""
    from data.trading_dates import equity_session_closed_today, last_completed_session
    if not equity_session_closed_today():
        return
    need = last_completed_session()
    if cache_has_bar(need):
        return
    log.info(f"post-close cache warm: S&P cache lacks {need} — refreshing SPY, VIX, S&P panel")
    from data.sp500 import download_sp500_prices, download_spy, download_vix
    download_spy()
    download_vix()
    download_sp500_prices()
    decision["warmed"] = need
    log.info(f"post-close cache warm done: caches hold {need}" if cache_has_bar(need) else f"post-close warm did NOT produce {need}")


def orders_waiting() -> int:
    """A1 orders queued for the open. Until they fill, the broker holds the
    old shares while the saved targets are the new ones, so a rehearsal would
    read every one as a mismatch (same reason the drift check waits)."""
    try:
        return len(AlpacaBroker(account=1).api.list_orders(status="open"))
    except Exception:
        return 0  # unreachable: let the checks run and say so


def maybe_preflight(today: str, decision: dict, force: bool = False) -> None:
    """Every ~3h (or on demand), rehearse the trade; banner when the answer changes."""
    target = hb.preflight_target(today)
    grid = previous_session(target)
    present = cache_has_bar(grid)
    prev = hb.read_preflight()
    if not force and not hb.recheck_due(prev, target, present):
        return
    waiting = orders_waiting()
    if waiting:
        decision["preflight_waiting"] = waiting
        (log.info if force else log.debug)(f"Pre-flight waits: {waiting} orders have not filled yet")
        return
    checks = run_preflight(target, grid)
    status = hb.evaluate(checks)
    failed = [c for c in checks if not c["ok"]]
    line = "; ".join(c["detail"] for c in failed) or next(c["detail"] for c in checks if c["name"] == "trade rehearsal")
    (log.warning if failed else log.info)(f"Pre-flight {status.upper()} (next rebalance {target}): {line}")
    notice, notified = hb.next_notice(prev, target, checks, today, manual=force)
    if notice == "blocked" and any(c["blocks"] for c in failed):
        title, msg = blocked_banner(1, line)
        notify_macos(title, msg[:220])
    elif notice == "blocked":
        notify_macos("Jim Pre-flight — ATTENTION", line[:220])
    elif notice == "cleared":
        notify_macos("Jim: trading is clear again", line[:220])
    elif notice == "eve_ok":
        notify_macos("Jim Pre-flight OK", f"{target} rebalance: {line}"[:220])
    hb.write_preflight(target, grid, checks, present, notified, manual=force)


def main() -> int:
    decision = {"decision": "error", "reason": "did not reach a decision"}
    try:
        return _main(decision)
    except Exception as e:
        decision.update(decision="error", reason=f"{type(e).__name__}: {e}"[:200], traceback=traceback.format_exc()[-1500:])
        log.error(f"scheduled_rebalance crashed: {e}", exc_info=True)
        return 1
    finally:
        try:
            hb.write_heartbeat(**decision)
        except Exception as e:  # never mask the run's own outcome
            log.error(f"heartbeat write failed: {e}")


def _main(decision: dict) -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--if-due", action="store_true", help="cron mode: exit silently unless due now")
    ap.add_argument("--dry-run", action="store_true", help="report due-ness and rehearse, trade nothing")
    ap.add_argument("--force", action="store_true", help="rebalance now regardless of schedule/window")
    ap.add_argument("--account", type=int, action="append", help="restrict to account(s)")
    ap.add_argument("--preflight", action="store_true", help="rehearse a trade now, sending nothing")
    args = ap.parse_args()
    decision["mode"] = "cron" if args.if_due else "manual"

    accounts = args.account or list(active_accounts())
    today = today_et()
    exp = expected_rebalance(today)
    grid = exp[1] if exp else previous_session(today)

    due = {}
    due_reasons = {}
    for acct in accounts:
        ok, why = (True, "forced") if args.force else is_due(acct, today)
        due[acct] = ok
        due_reasons[acct] = why
        # cron mode fires 144x/day; only due-ness is worth a log line there
        (log.info if (ok or not args.if_due) else log.debug)(
            f"Account {acct}: {'DUE' if ok else 'not due'} — {why}")
    todo = [a for a, ok in due.items() if ok]
    decision.update(today=today, grid=grid, next_rebalance=next_live_rebalance_date(today))
    if args.preflight:
        maybe_preflight(today, decision, force=True)
        decision.update(decision="preflight", reason="manual pre-flight run")
        return 0
    if not todo:
        decision.update(decision="not_due", reason=next(iter(due_reasons.values()), ""))
        try:
            warm_caches_after_close(decision)
        except Exception as e:  # a failed warm must not stop the pre-flight from reporting it
            log.error(f"post-close cache warm failed: {e}")
        maybe_preflight(today, decision)
        return 0

    if not args.force:
        ok, why = in_trade_window(AlpacaBroker(account=todo[0]))
        log.info(f"Trade window: {why}")
        if not ok:
            decision.update(decision="due_waiting_window", reason=why)
            maybe_preflight(today, decision)
            return 0

    # The ranking must come from the grid bar. Refresh once if it's missing
    # (slow — ~5 min of Alpaca bars — but inside the window beats a stale book).
    if not args.dry_run and not cache_has_bar(grid):
        log.warning(f"S&P cache lacks the grid bar {grid} — forcing a refresh inside the window")
        from data.sp500 import download_sp500_prices
        download_sp500_prices(force_refresh=True)
        if not cache_has_bar(grid):
            log.error(f"S&P cache still lacks {grid} after refresh — not trading")
            notify_macos("Jim Scheduled Rebalance — ATTENTION", f"grid bar {grid} missing from S&P cache after refresh; no trade")
            decision.update(decision="blocked", reason=f"grid bar {grid} missing from S&P cache after refresh")
            return 1

    log.info(f"Scheduled rebalance starting: accounts {todo} (grid {grid}, ET {datetime.now(ET):%H:%M})")
    results = [rebalance_account(a, source=SOURCE, dry_run=args.dry_run, log=log,
                                 require_signal_asof=None if args.force else grid) for a in todo]

    parts = []
    for r in results:
        label = ACCOUNT_INFO[r["account"]]["label"]
        if r["status"] == "executed":
            parts.append(f"{label}: {r['orders']} orders" + (f" ({r['failed']} failed)" if r.get("failed") else ""))
        else:
            what = f"dry run, would be {r['would']} ({r['orders']} orders)" if args.dry_run else r["status"].upper()
            parts.append(f"{label}: {what}" + (f" — {r.get('reason') or r.get('error') or ''}"[:80]))
    summary = "; ".join(parts)
    log.info(f"Scheduled rebalance done: {summary}")
    bad = any(r["status"] not in (*TRADED, "dry_run") for r in results)
    decision.update(decision="dry_run" if args.dry_run else ("blocked" if bad else "executed"), reason=summary[:200])
    if not args.dry_run:
        notify_macos("Jim Scheduled Rebalance" + (" — ATTENTION" if bad else ""), summary[:200])
    return 0


if __name__ == "__main__":
    sys.exit(main())
