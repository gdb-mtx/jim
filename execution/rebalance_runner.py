"""One guarded rebalance for one account — the shared path for every
unattended caller (filter monitor flips, the scheduled 21-day rebalance).

Validation gate → per-account file lock → compute (reconciliation, halt,
prices) → price-staleness recheck → execute → journal (always, even on a
raise) → snapshot → expected-positions baseline. Extracted from
scripts/filter_check.py on 2026-09-09 when the scheduled rebalance needed
the identical path under a different journal source tag.

`dry_run=True` is the dress rehearsal: the same path up to the point of
sending orders. The daily pre-flight runs it so a block shows up the day it
starts, not on the day of a trade (2026-12-24).
"""

import logging
from contextlib import nullcontext

import requests

from api.locks import file_rebalance_lock
from data.snapshots import take_snapshot
from execution.alpaca_broker import ACCOUNT_INFO, AlpacaBroker
from execution.rebalance import (
    check_price_staleness,
    compute_rebalance,
    execute_rebalance,
)
from execution.notifications import notify_macos
from execution.position_reconciliation import blocked_banner
from execution.rebalance_log import log_rebalance
from execution.risk_manager import RiskManager
from execution.validation_gate import ValidationGateError, require_validated

_default_log = logging.getLogger("fire.rebalance_runner")


def rebalance_account(
    account: int,
    *,
    source: str,
    dry_run: bool = False,
    log: logging.Logger | None = None,
    require_signal_asof: str | None = None,
) -> dict:
    """Run a full rebalance for one account. Returns a result summary dict
    whose `status` is one of: dry_run, unvalidated, halted, position_mismatch,
    price_error, price_drift, stale_ranking, no_trades, executed,
    execute_error, locked, error.

    `dry_run`: take every step a real rebalance takes except the lock (it
    must never make a real trade wait) and the orders. Returns status
    "dry_run" plus `would`, the status a real run would have returned.

    `require_signal_asof` (ISO date): refuse to execute unless the ranking
    being traded was computed on exactly that grid date — the scheduled
    rebalance passes the session before its rebalance date, so a price cache
    missing that bar can never put a month-old ranking on (2026-10-20).
    """
    log = log or _default_log
    if dry_run:
        r = _attempt(account, source, log, require_signal_asof, send=False)
        return {**r, "status": "dry_run", "would": r["status"]}
    return _attempt(account, source, log, require_signal_asof, send=True)


def _attempt(account: int, source: str, log: logging.Logger,
             require_signal_asof: str | None, *, send: bool) -> dict:
    strategy_id = ACCOUNT_INFO[account]["strategy"]
    label = ACCOUNT_INFO[account]["label"]

    log.info(f"  Account {account} ({label}): {'rebalancing' if send else 'DRY RUN of'} "
             f"strategy={strategy_id} source={source}")

    try:
        require_validated(account)
    except ValidationGateError as e:
        log.warning(f"  Account {account}: validation gate blocked — {e}")
        return {"account": account, "status": "unvalidated", "orders": 0, "reason": str(e)}

    try:
        with file_rebalance_lock(account) if send else nullcontext():
            broker = AlpacaBroker(account=account)
            risk_mgr = RiskManager(account=account)

            result = compute_rebalance(
                broker=broker,
                strategy_id=strategy_id,
                risk_manager=risk_mgr,
            )

            if result.risk_check.get("halted"):
                log.warning(f"  Account {account}: catastrophe halt active — skipping")
                return {"account": account, "status": "halted", "orders": 0,
                        "reason": "the -35% catastrophe halt is on; it needs a manual reset"}

            if result.position_mismatch:
                log.error(f"  Account {account}: position reconciliation failed — skipping")
                if send:
                    notify_macos(*blocked_banner(account, result.position_mismatch_summary))
                return {"account": account, "status": "position_mismatch", "orders": 0,
                        "reason": result.position_mismatch_summary}

            if result.price_error:
                log.error(f"  Account {account}: missing prices {result.missing_prices}")
                return {"account": account, "status": "price_error", "orders": 0,
                        "reason": f"no price for {', '.join(result.missing_prices) or 'a held stock'}"}

            # Price staleness check
            if result.prices:
                drifted = check_price_staleness(broker, result.prices)
                if drifted:
                    log.error(f"  Account {account}: price drift detected: {drifted}")
                    return {"account": account, "status": "price_drift", "orders": 0,
                            "reason": "prices moved over 2% or vanished while computing: "
                                      + ", ".join(d["symbol"] for d in drifted)}

            if require_signal_asof and result.signal_asof != require_signal_asof:
                log.error(f"  Account {account}: ranking as of {result.signal_asof or '?'}, "
                          f"expected {require_signal_asof} — refusing to trade a stale book")
                return {"account": account, "status": "stale_ranking", "orders": 0,
                        "reason": f"ranking as of {result.signal_asof or '?'}, expected {require_signal_asof}"}

            if not result.orders:
                log.info(f"  Account {account}: no trades needed")
                return {"account": account, "status": "no_trades", "orders": 0,
                        "signal_asof": result.signal_asof}

            if not send:
                log.info(f"  Account {account}: DRY RUN — {len(result.orders)} orders ready, none sent")
                return {"account": account, "status": "executed", "orders": len(result.orders),
                        "signal_asof": result.signal_asof}

            # Execute — try/finally so the journal survives any raise (R4)
            order_results: list[dict] = []
            execute_error: str | None = None
            try:
                order_results = execute_rebalance(broker, result)
            except Exception as e:
                execute_error = f"{type(e).__name__}: {e}"
                log.error(f"  Account {account}: execute raised: {execute_error}", exc_info=True)
            finally:
                failed = [o for o in order_results if o.get("status") == "error"]
                log_rebalance(
                    account=account,
                    strategy_id=strategy_id,
                    portfolio_value=result.portfolio_value,
                    orders_submitted=len(order_results),
                    orders_failed=len(failed),
                    order_details=order_results,
                    spy_filter_active=result.spy_filter_active,
                    spy_filter_scalar=result.spy_filter_scalar,
                    btc_filter_active=result.btc_filter_active,
                    btc_filter_scalar=result.btc_filter_scalar,
                    vol_scalar=result.vol_scalar,
                    vol_scalar_diagnostics=result.vol_scalar_diagnostics,
                    raw_signal_weights=result.raw_signal_weights,
                    post_filter_weights=result.post_filter_weights,
                    execute_error=execute_error,
                    source=source,
                    prices=result.prices,
                    target_positions=result.target_positions,
                    signal_asof=result.signal_asof,
                )

            if execute_error:
                return {"account": account, "status": "execute_error",
                        "orders": len(order_results), "error": execute_error}

            take_snapshot(account)

            from execution.position_reconciliation import save_expected_positions
            save_expected_positions(account, result.target_positions or {}, result.portfolio_value)

            log.info(
                f"  Account {account}: {len(order_results)} orders"
                + (f" ({len(failed)} failed)" if failed else "")
            )
            return {
                "account": account,
                "status": "executed",
                "orders": len(order_results),
                "failed": len(failed),
                "signal_asof": result.signal_asof,
            }

    except requests.RequestException as e:  # an OSError too, so it must come first
        log.error(f"  Account {account}: network error: {e}")
        return {"account": account, "status": "error", "error": f"network: {e}", "orders": 0}
    except OSError:
        log.warning(f"  Account {account}: locked by another process — skipping")
        return {"account": account, "status": "locked", "orders": 0}
    except Exception as e:
        log.error(f"  Account {account}: rebalance failed: {e}", exc_info=True)
        return {"account": account, "status": "error", "error": str(e), "orders": 0}
