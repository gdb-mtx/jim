#!/usr/bin/env python3
"""Filter monitor: detect SPY/BTC filter flips and auto-rebalance affected accounts. Launchd-fired."""

import argparse
import fcntl
import logging

import pandas as pd
import logging.handlers
import os
import sys
import time
from contextlib import contextmanager
from pathlib import Path

# Ensure project root is on sys.path for imports
PROJECT_ROOT = Path(__file__).parent.parent
sys.path.insert(0, str(PROJECT_ROOT))

from data import filter_state
from data.snapshots import take_snapshot
from execution.alpaca_broker import ACCOUNT_INFO, AlpacaBroker
from execution.notifications import notify_macos
from execution.rebalance_runner import rebalance_account
from execution.tail_leg import SIGNAL_RATIO
from strategies.portfolio import compute_btc_trend_filter, compute_spy_trend_filter

# --- Config ---

LOG_FILE = PROJECT_ROOT / "data" / "filter_check.log"

# A3 + A4 retired (validation gate blocks them independently of this map;
# removed here so a BTC flip doesn't even attempt an A4 rebalance). The btc
# scope still computes/persists filter state for monitoring.
ACCOUNT_FILTERS = {
    1: "spy",
}

VALID_SCOPES = ("all", "spy", "btc")

# Rebalance outcomes that leave the account where the new filter wants it.
# Anything else (blocked, locked, errored) keeps the flip pending.
_FLIP_DONE_STATUSES = ("executed", "no_trades")

# VIX9D/VIX3M at or above this = deep backwardation — the tail-leg entry
# signal. Alerts + drives the A3 paper pilot (execution/tail_leg.py, which
# owns the threshold); real-money tail adoption stays a manual decision on
# the pilot's record.
TAIL_BACKWD_RATIO = SIGNAL_RATIO

# Cross-process lock: equity + crypto LaunchAgents can fire concurrently and interleave log writes.
_FILTER_CHECK_LOCK_PATH = PROJECT_ROOT / "data" / "risk_state" / "filter_check.lock"
_FILTER_CHECK_LOCK_TIMEOUT_S = 120.0


@contextmanager
def _filter_check_lock():
    """Serialize concurrent filter_check.py runs across processes.

    Polling acquisition (0.1s interval) so we don't block in fcntl when
    another instance is alive. Times out after 120s — generous given a
    typical run takes 1-3s, but caps the worst case where one instance
    has wedged on a network call.
    """
    _FILTER_CHECK_LOCK_PATH.parent.mkdir(parents=True, exist_ok=True)
    fd = os.open(str(_FILTER_CHECK_LOCK_PATH), os.O_CREAT | os.O_RDWR)
    try:
        deadline = time.monotonic() + _FILTER_CHECK_LOCK_TIMEOUT_S
        while True:
            try:
                fcntl.flock(fd, fcntl.LOCK_EX | fcntl.LOCK_NB)
                break
            except OSError:
                if time.monotonic() >= deadline:
                    raise TimeoutError(
                        f"filter_check.py lock timeout after "
                        f"{_FILTER_CHECK_LOCK_TIMEOUT_S}s — another instance "
                        f"is wedged"
                    )
                time.sleep(0.1)
        try:
            yield
        finally:
            fcntl.flock(fd, fcntl.LOCK_UN)
    finally:
        os.close(fd)


logging.basicConfig(
    level=logging.INFO,
    format="%(asctime)s [%(levelname)s] %(message)s",
    handlers=[
        logging.StreamHandler(),
        logging.FileHandler(LOG_FILE),
    ],
)
logging.Formatter.converter = time.gmtime
log = logging.getLogger("fire.filter_check")


def compute_filters(scope: str = "all") -> dict:
    """Compute current SPY and/or BTC filter scalars.

    `force_refresh=True` on every download so the cached 16h parquet is
    bypassed — filter decisions are always made against a freshly-fetched
    last close. The refresh writes to cache so subsequent non-filter
    readers (dashboard, API) get the up-to-date values too.

    Args:
        scope: "all" | "spy" | "btc" — restrict which filters to compute.
            The crypto-every-4h plist uses scope="btc" to skip the SPY
            download entirely; the equity end-of-day plist uses
            scope="spy".

    Returns:
        Dict with whichever of `spy_*` / `btc_*` fields are in scope.
    """
    from data.pipeline import download_and_cache
    from data.alpaca_crypto_bars import get_btc_bars

    result: dict = {}

    if scope in ("all", "spy"):
        from data.sp500 import download_spy
        spy_prices = download_spy(force_refresh=True)
        spy_close = spy_prices["SPY"] if "SPY" in spy_prices.columns else spy_prices.squeeze()
        spy_ma = spy_close.rolling(200).mean()
        spy_filter = compute_spy_trend_filter()
        result.update({
            "spy_scalar": float(spy_filter.iloc[-1]),
            "spy_price": round(float(spy_close.iloc[-1]), 2),
            "spy_ma200": round(float(spy_ma.iloc[-1]), 2),
        })

        # VIX term-structure ratio — tail-signal input. Alert-only downstream;
        # never triggers a rebalance. Failure must never block the SPY filter.
        try:
            from data.cboe import fetch_cboe_index
            v9d, v3m = fetch_cboe_index("VIX9D"), fetch_cboe_index("VIX3M")
            vixes = pd.concat([v9d, v3m], axis=1).dropna()
            if not vixes.empty:
                ratio = float(vixes["^VIX9D"].iloc[-1] / vixes["^VIX3M"].iloc[-1])
                result.update({
                    "vix_ratio": round(ratio, 4),
                    "vix_backwardation": 1.0 if ratio >= TAIL_BACKWD_RATIO else 0.0,
                })
        except Exception as e:
            log.warning(f"VIX ratio fetch failed (non-fatal): {e}")

        # Macro composite votes — alert-only regime sensor (never scales
        # weights; see strategies/macro_composite.py docstring).
        try:
            from strategies.macro_composite import compute_live_macro_state
            result.update(compute_live_macro_state())
        except Exception as e:
            log.warning(f"macro composite fetch failed (non-fatal): {e}")

    if scope in ("all", "btc"):
        # BTC filter pulls bars from Alpaca (broker-native, no publishing
        # delay) — replaced yfinance 2026-05-06 per HANDOFF_ALPACA_BARS.md.
        btc_prices = get_btc_bars(start="2021-01-01")
        btc_ma = btc_prices.rolling(125).mean()
        btc_filter = compute_btc_trend_filter()
        result.update({
            "btc_scalar": float(btc_filter.iloc[-1]),
            "btc_price": round(float(btc_prices.iloc[-1]), 2),
            "btc_ma125": round(float(btc_ma.iloc[-1]), 2),
        })

    return result


def notify(title: str, message: str):
    """Thin wrapper — delegates to the shared `execution.notifications` helper."""
    notify_macos(title, message)


def main():
    parser = argparse.ArgumentParser(description="Jim filter monitor")
    parser.add_argument("--dry-run", action="store_true", help="Check only, no trades")
    parser.add_argument(
        "--filter",
        choices=VALID_SCOPES,
        default="all",
        help="Scope: 'all' (both), 'spy' (equity only), 'btc' (crypto only). "
             "Plists pass 'spy' at 4:30 PM ET and 'btc' every 4h.",
    )
    args = parser.parse_args()

    # Source tag — set by the plist so we can distinguish launchd vs manual
    # runs in the log without relying on time-of-day inference.
    source = os.environ.get("FIRE_FILTER_CHECK_SOURCE", "manual")

    # Acquire the cross-process lock BEFORE writing the header line. Otherwise
    # two concurrent instances would both write headers, then their results
    # would interleave in the log file regardless of serialization. Holding
    # the lock for the full main() body keeps each invocation's log output
    # contiguous so the parser can attribute it correctly.
    with _filter_check_lock():
        _run_check(args, source)
        # Daily equity snapshots piggyback on the SPY cron (6x/day, idempotent
        # per day). Until 2026-08-08 snapshots only ran at API-server startup
        # or rebalance execute, so the dashboard equity charts silently froze
        # whenever the server stayed up between rebalances (18-day gap).
        if args.filter in ("all", "spy") and not args.dry_run:
            _daily_snapshot()
            _daily_drift_check()


def _daily_snapshot():
    """Backfill + record equity snapshots. Must never break the filter run."""
    try:
        from execution.alpaca_broker import active_accounts
        from data.snapshots import backfill_from_alpaca, take_snapshot

        from data.trading_dates import equity_session_closed_today
        for acct in active_accounts():
            backfill_from_alpaca(acct)
            # Only the post-close fire may write today's row: an intraday
            # take_snapshot dated as the close was ±0.5% of pure noise in
            # every scorecard comparison (2026-09-25). Alpaca's history
            # backfills the day either way.
            if equity_session_closed_today():
                take_snapshot(acct)
        log.info("Daily equity snapshots recorded")
    except Exception as e:
        log.error(f"snapshot step failed (filter run unaffected): {e}")

    # Keep the S&P 500 cache warm from cron so a new session's refresh lands
    # here, not in a user-facing request. Non-forced: a no-op once the cache
    # holds the last completed session, so this downloads at most once a
    # session (the 2026-08-08 refresh pile-up was a preview paying for it).
    try:
        from data.sp500 import download_sp500_prices
        from data.trading_dates import equity_session_closed_today

        # Post-close only: a pre-close refresh drops today's row as unsettled
        # and would be refreshed again after the close (two downloads/day).
        if equity_session_closed_today():
            download_sp500_prices()
    except Exception as e:
        log.error(f"S&P cache warm failed (filter run unaffected): {e}")


def _daily_drift_check():
    """Diff broker positions against the last rebalance's saved targets.

    Reconciliation previously ran only inside compute_rebalance — drift
    between rebalances (manual orders, corporate actions, phantom fills)
    went unnoticed for up to 21 trading days. Piggybacks on the SPY cron
    like _daily_snapshot; must never break the filter run.
    """
    try:
        from execution.alpaca_broker import AlpacaBroker, active_accounts
        from execution.position_reconciliation import blocked_banner, check_position_consistency

        clean = True
        for acct in active_accounts():
            broker = AlpacaBroker(account=acct)
            # Orders placed after the close fill at the next open. Until then
            # the broker holds the pre-trade shares while the saved targets
            # are post-trade, so every queued order read as drift (2026-11-30:
            # a false "Jim Drift" on all 15 names). Check once they've filled.
            waiting = broker.api.list_orders(status="open")
            if waiting:
                clean = False
                log.info(f"drift check deferred for account {acct}: {len(waiting)} orders waiting to fill")
                continue
            recon = check_position_consistency(acct, broker.get_position_map(), broker=broker)
            if not recon.consistent:
                clean = False
                log.warning(f"DRIFT account {acct}: {recon.details[:300]}")
                notify(*blocked_banner(acct, recon.summary))
        if clean:
            log.info("Daily drift check clean")
    except Exception as e:
        log.error(f"drift check failed (filter run unaffected): {e}")


def _run_check(args, source: str):
    log.info("=" * 60)
    log.info(f"Jim Filter Check starting (source={source}, scope={args.filter})")

    # Load .env for Alpaca credentials
    env_file = PROJECT_ROOT / ".env"
    if env_file.exists():
        from dotenv import load_dotenv
        load_dotenv(env_file)

    # Compute current filter values (scope-restricted; force_refresh always on)
    t0 = time.time()
    current = compute_filters(scope=args.filter)
    parts = []
    if "spy_scalar" in current:
        parts.append(
            f"SPY={current['spy_scalar']} (${current['spy_price']} vs MA ${current['spy_ma200']})"
        )
    if "btc_scalar" in current:
        parts.append(
            f"BTC={current['btc_scalar']} (${current['btc_price']} vs MA ${current['btc_ma125']})"
        )
    if "vix_ratio" in current:
        parts.append(f"VIX9D/3M={current['vix_ratio']}")
    if "macro_votes" in current:
        parts.append(f"macro={current['macro_votes']:.0f}/5 votes")
    log.info(f"Filters computed in {time.time() - t0:.1f}s: " + ", ".join(parts))

    # Load previous state (uses shared module with file lock; also writes
    # are serialized so the FastAPI APScheduler job can update this file
    # without racing with us).
    prev = filter_state.load()
    first_run = not prev

    # Detect changes — only for scalars in scope
    spy_changed = (
        "spy_scalar" in current
        and prev.get("spy_scalar") is not None
        and current["spy_scalar"] != prev.get("spy_scalar")
    )
    btc_changed = (
        "btc_scalar" in current
        and prev.get("btc_scalar") is not None
        and current["btc_scalar"] != prev.get("btc_scalar")
    )

    if first_run:
        log.info("First run — seeding filter state, no rebalance triggered")
        if not args.dry_run:
            seed = {**current}
            filter_state.save({
                **seed,
                "last_spy_flip": None,
                "last_btc_flip": None,
            })
        notify("Jim Filter Monitor", f"Initialized ({args.filter}). {', '.join(parts)}")
        return

    # VIX tail signal — alert-only, independent of the rebalance-triggering
    # filters above. Fires on the backwardation threshold crossing in either
    # direction; state fields persist via the update_fields calls below.
    if "vix_backwardation" in current:
        prev_bw = prev.get("vix_backwardation")
        cur_bw = current["vix_backwardation"]
        if prev_bw is not None and cur_bw != prev_bw:
            if cur_bw == 1.0:
                msg = (
                    f"VIX9D/VIX3M = {current['vix_ratio']} ≥ {TAIL_BACKWD_RATIO} — deep "
                    f"backwardation. Tail-leg (VIXY) entry signal; crash-regime risk elevated."
                )
            else:
                msg = (
                    f"VIX9D/VIX3M = {current['vix_ratio']} back below {TAIL_BACKWD_RATIO} — "
                    f"backwardation over. Tail-leg exit signal."
                )
            log.warning(f"TAIL SIGNAL: {msg}")
            notify("Jim Tail Signal", msg)

            # Paper pilot (A3, George-approved 2026-07-18): execute the
            # runbook trade automatically so the insurance rule builds a
            # live track record. Guards + state in execution/tail_leg.py;
            # a pilot failure must never break the filter run.
            try:
                from execution.tail_leg import enter_tail_leg, exit_tail_leg
                if cur_bw == 1.0:
                    pilot = enter_tail_leg(current["vix_ratio"], dry_run=args.dry_run)
                else:
                    pilot = exit_tail_leg(current["vix_ratio"], dry_run=args.dry_run)
                log.info(f"tail_leg pilot: {pilot}")
                if pilot.get("status") in ("entered", "exited"):
                    notify("Jim Tail Pilot (A3 paper)", f"{pilot['status'].upper()} — {pilot}")
            except Exception as e:
                log.error(f"tail_leg pilot failed (filter run unaffected): {e}")

    # Macro composite alert — fires when the vote count changes and either
    # side of the transition is in actionable territory (>= 2 votes).
    if "macro_votes" in current:
        prev_votes = prev.get("macro_votes")
        cur_votes = current["macro_votes"]
        if prev_votes is not None and cur_votes != prev_votes and max(cur_votes, prev_votes) >= 2:
            detail = ", ".join(
                name for name in ("credit", "dollar", "vix_ts", "breadth", "defense")
                if current.get(f"macro_{name}") == 1.0
            ) or "none"
            direction = "RISK-OFF building" if cur_votes > prev_votes else "easing"
            msg = (f"Macro composite {prev_votes:.0f} → {cur_votes:.0f}/5 votes ({direction}). "
                   f"Stressed sensors: {detail}. Historical lead over SPY-200d: 34-56 days.")
            log.warning(f"MACRO ALERT: {msg}")
            notify("Jim Macro Composite", msg)

    if not spy_changed and not btc_changed:
        log.info("No filter changes detected")
        # Update prices/MAs and last_checked. Only include scope fields so
        # we don't clobber out-of-scope data from the other plist's last run.
        if not args.dry_run:
            filter_state.update_fields(current)
        labels = []
        if "spy_scalar" in current:
            labels.append(f"SPY={'BULL' if current['spy_scalar'] == 1.0 else 'BEAR'}")
        if "btc_scalar" in current:
            labels.append(f"BTC={'BULL' if current['btc_scalar'] == 1.0 else 'BEAR'}")
        notify("Jim Filter Check", f"No changes. " + ", ".join(labels))
        return

    # --- Filter changed — rebalance affected accounts ---

    changes = []
    accounts_to_rebalance = []

    if spy_changed:
        direction = "BULLISH" if current["spy_scalar"] == 1.0 else "DEFENSIVE"
        log.info(f"SPY filter changed: {prev.get('spy_scalar')} → {current['spy_scalar']} ({direction})")
        changes.append(f"SPY → {direction}")
        accounts_to_rebalance.extend([a for a, f in ACCOUNT_FILTERS.items() if f == "spy"])

    if btc_changed:
        direction = "BULLISH" if current["btc_scalar"] == 1.0 else "CASH"
        log.info(f"BTC filter changed: {prev.get('btc_scalar')} → {current['btc_scalar']} ({direction})")
        changes.append(f"BTC → {direction}")
        accounts_to_rebalance.extend([a for a, f in ACCOUNT_FILTERS.items() if f == "btc"])

    # Execute rebalances
    results = []
    for account in accounts_to_rebalance:
        result = rebalance_account(account, source="filter_monitor", dry_run=args.dry_run, log=log)
        results.append(result)

    # Persist the flip, but only if every account it drives was rebalanced.
    # The saved scalar means "what the book was last traded against", so an
    # untraded flip stays pending and the next 4h run tries again (2026-12-24:
    # a blocked rebalance was saved as done and never retried).
    # `track_flips` stamps `last_spy_flip` / `last_btc_flip` on a real change.
    pending = {
        f"{ACCOUNT_FILTERS[r['account']]}_scalar"
        for r in results if r["status"] not in _FLIP_DONE_STATUSES
    }
    if not args.dry_run:
        filter_state.update_fields(
            {k: v for k, v in current.items() if k not in pending},
            track_flips=tuple(k for k in ("spy_scalar", "btc_scalar") if k in current and k not in pending),
        )

    # Summary notification
    executed = [r for r in results if r["status"] == "executed"]
    total_orders = sum(r["orders"] for r in executed)
    change_str = ", ".join(changes)
    if args.dry_run:
        would = "; ".join(f"acct {r['account']} would be {r['would']}" + (f": {r['reason']}" if r.get("reason") else "")
                          for r in results)
        notify("Jim Filter Monitor (DRY RUN)", f"{change_str}. {would}"[:220])
    elif pending:
        blocked = "; ".join(
            f"acct {r['account']} {r['status']}: {r.get('reason') or r.get('error') or 'see log'}"
            for r in results if r["status"] not in _FLIP_DONE_STATUSES
        )
        log.error(f"FLIP NOT TRADED ({change_str}) — will retry next run. {blocked}")
        notify("Jim Filter Monitor — NOT TRADED", f"{change_str}. Retrying next run. {blocked}"[:220])
    elif executed:
        notify("Jim Filter Monitor", f"{change_str}. Rebalanced {len(executed)} accounts, {total_orders} orders.")
    else:
        notify("Jim Filter Monitor", f"{change_str}. No trades needed.")

    log.info(f"Filter check complete: {change_str}")
    for r in results:
        log.info(f"  Account {r['account']}: {r['status']} ({r['orders']} orders)")


if __name__ == "__main__":
    main()
