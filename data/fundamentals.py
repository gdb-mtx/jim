"""Frozen-shares market-cap helper for the cap-weight research diagnostic.

We store close prices only — no historical market caps anywhere. For a
*directional* "is the SPY gap weighting or picks" test, frozen shares
(current shares outstanding x historical price) is adequate: the concentration
effect is driven by mega-caps whose size *ordering* is robust to share-count
error. This is NOT production-grade weighting — buybacks/splits/issuance make
per-stock caps 5-20% off historically. See
docs/research/BREAKTHROUGH_VECTORS_MAY2026.md.

Shares outstanding come from SEC EDGAR's free XBRL API (2026-12-11; Yahoo
before). EDGAR's fair-access policy requires a User-Agent naming the
requester: set SEC_EDGAR_USER_AGENT in .env, e.g. "FIRE research
you@example.com". Multi-class companies get the company-level figure under
each of their tickers.

Research-only. Lives in data/ (no imports from backtesting/), so a live-safe
strategy can consume caps via injection without breaking the
strategies/portfolio_config.py import invariant.
"""

import json
import logging
import os
import time
from pathlib import Path

import pandas as pd
import requests

from data.pipeline import write_parquet_atomic

DATA_DIR = Path(__file__).parent
SHARES_CACHE = DATA_DIR / "raw" / "shares_outstanding.parquet"
TICKER_MAP_CACHE = DATA_DIR / "raw" / "sec_company_tickers.json"
logger = logging.getLogger(__name__)

_EDGAR_THROTTLE_S = 0.12  # SEC fair-access limit: 10 requests/second
_SHARE_CONCEPTS = ("dei/EntityCommonStockSharesOutstanding", "us-gaap/CommonStockSharesOutstanding")


def edgar_headers() -> dict[str, str]:
    """SEC EDGAR request headers; the User-Agent comes from SEC_EDGAR_USER_AGENT in .env."""
    from dotenv import load_dotenv

    load_dotenv(DATA_DIR.parent / ".env")
    agent = os.environ.get("SEC_EDGAR_USER_AGENT", "").strip()
    if not agent:
        raise RuntimeError(
            "SEC EDGAR requires a User-Agent naming the requester: set "
            "SEC_EDGAR_USER_AGENT in .env (e.g. 'FIRE research you@example.com')."
        )
    return {"User-Agent": agent}


def ticker_to_cik(headers: dict[str, str]) -> dict[str, int]:
    """SEC's ticker → CIK map (cached 7 days), keyed in dash form (BRK-B)."""
    if TICKER_MAP_CACHE.exists() and time.time() - TICKER_MAP_CACHE.stat().st_mtime < 7 * 86400:
        raw = json.loads(TICKER_MAP_CACHE.read_text())
    else:
        r = requests.get("https://www.sec.gov/files/company_tickers.json", headers=headers, timeout=30)
        r.raise_for_status()
        raw = r.json()
        TICKER_MAP_CACHE.parent.mkdir(parents=True, exist_ok=True)
        TICKER_MAP_CACHE.write_text(json.dumps(raw))
    return {row["ticker"].upper().replace(".", "-"): int(row["cik_str"]) for row in raw.values()}


def _fetch_one(cik: int, headers: dict[str, str]) -> float | None:
    """Latest reported shares outstanding for one company, or None."""
    for concept in _SHARE_CONCEPTS:
        time.sleep(_EDGAR_THROTTLE_S)
        r = requests.get(
            f"https://data.sec.gov/api/xbrl/companyconcept/CIK{cik:010d}/{concept}.json",
            headers=headers, timeout=30,
        )
        if r.status_code == 404:
            continue
        r.raise_for_status()
        facts = r.json().get("units", {}).get("shares", [])
        if facts:
            latest = max(facts, key=lambda f: (f.get("end", ""), f.get("filed", "")))
            if latest.get("val"):
                return float(latest["val"])
    return None


def get_shares_outstanding(tickers, force_refresh: bool = False) -> pd.Series:
    """Current shares outstanding per ticker (frozen snapshot, cached to parquet).

    Returns a Series indexed by ticker, reindexed to `tickers` (NaN where a
    share count can't be fetched — callers treat a missing cap as 0 weight).
    Only ever-failing tickers are re-attempted on subsequent runs; successes
    persist.
    """
    tickers = list(dict.fromkeys(tickers))  # dedupe, preserve order

    cached = pd.Series(dtype="float64")
    if SHARES_CACHE.exists() and not force_refresh:
        cached = pd.read_parquet(SHARES_CACHE)["shares"]

    missing = [t for t in tickers if t not in cached.index]
    if missing:
        logger.info(
            "Fetching shares outstanding from SEC EDGAR for %d tickers (%d already cached)...",
            len(missing), len(cached),
        )
        headers = edgar_headers()
        ciks = ticker_to_cik(headers)
        fetched: dict[str, float] = {}

        def _persist():
            # Incremental write so a slow/interrupted 500-ticker fetch keeps progress.
            if fetched:
                merged = pd.concat([cached, pd.Series(fetched, dtype="float64")])
                write_parquet_atomic(merged.to_frame("shares"), SHARES_CACHE)

        for i, t in enumerate(missing, 1):
            cik = ciks.get(t.upper())
            shares = _fetch_one(cik, headers) if cik else None
            if shares and shares > 0:
                fetched[t] = shares
            if i % 50 == 0:
                logger.info("  ...%d/%d", i, len(missing))
                _persist()
        _persist()
        if fetched:
            cached = pd.concat([cached, pd.Series(fetched, dtype="float64")])
        n_failed = len(missing) - len(fetched)
        if n_failed:
            logger.warning(
                "No shares data for %d/%d fetched tickers (omitted from caps)",
                n_failed, len(missing),
            )

    return cached.reindex(tickers)


def build_market_caps(prices: pd.DataFrame, force_refresh: bool = False) -> pd.DataFrame:
    """Historical market caps = frozen current shares x historical price.

    Same shape as `prices` (DatetimeIndex x ticker columns). Columns with no
    shares data come out all-NaN; the strategy's cap-weight branch drops those
    names to 0 weight. Caps are recomputed each call (cheap); only the shares
    snapshot is cached.
    """
    shares = get_shares_outstanding(list(prices.columns), force_refresh=force_refresh)
    return prices.mul(shares.reindex(prices.columns), axis=1)
