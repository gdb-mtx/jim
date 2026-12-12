"""Shared price-cache helpers and the ETF-universe panel.

The ETF panel (`download_and_cache`, cache `etf_prices`) is Alpaca SIP from
2016 spliced onto the frozen pre-2016 segment in data/banked/ — the same
source and splice as the S&P panel and the SPY filter. Yahoo (yfinance) is
gone from the project as of 2026-12-11 (DATA_SOURCES.md).
"""

import os
import threading
import time
from pathlib import Path

import pandas as pd

DATA_DIR = Path(__file__).parent

ETF_CACHE_FLOOR = "2005-01-01"
ETF_BANKED = DATA_DIR / "banked" / "etf_pre2016.parquet"

# A refresh that comes back still content-stale means the source hasn't
# published the last session yet (CBOE's evening VIX file, Alpaca's 15-minute
# SIP delay right after the close). Re-downloading on every call can't change
# that: on 2026-12-11 one dashboard page load re-downloaded the ETF panel 25x
# and VIX 42x — about a CPU-minute per server start. A cache written less than
# this long ago is reused; the first caller after the window tries again.
STALE_RETRY_MINUTES = 5

# One ETF-panel refresh at a time; callers that waited re-read what it wrote.
_REFRESH_LOCK = threading.Lock()


def write_parquet_atomic(df: pd.DataFrame, path: Path | str) -> None:
    """Atomic parquet write via tmp + os.replace."""
    path = Path(path)
    tmp = path.with_suffix(path.suffix + ".tmp")
    path.parent.mkdir(parents=True, exist_ok=True)
    df.to_parquet(tmp)
    os.replace(tmp, path)


def refreshed_recently(path: Path | str, minutes: float = STALE_RETRY_MINUTES) -> bool:
    """True when `path` was written less than `minutes` ago (see STALE_RETRY_MINUTES)."""
    try:
        return (time.time() - Path(path).stat().st_mtime) < minutes * 60
    except FileNotFoundError:
        return False


def download_prices(
    symbols: list[str],
    start: str = ETF_CACHE_FLOOR,
    end: str | None = None,
) -> pd.DataFrame:
    """Daily adjusted closes: Alpaca SIP from 2016, with the banked pre-2016
    segment spliced on for the symbols it holds (the ETF universe). Other
    symbols start at the Alpaca floor."""
    from data.alpaca_equity_bars import ALPACA_EQUITY_FLOOR, get_equity_closes, splice_banked
    from data.sp500 import BANKED_OVERLAP_END

    if not symbols:
        raise ValueError("symbols list is empty")
    prices = get_equity_closes(symbols, start=ALPACA_EQUITY_FLOOR, end=end)
    if start < ALPACA_EQUITY_FLOOR:
        if not ETF_BANKED.exists():
            raise RuntimeError(
                f"{ETF_BANKED} missing — pre-2016 ETF history is banked once "
                f"(scripts/bank_pre2016.py); restore it from backup."
            )
        banked = pd.read_parquet(ETF_BANKED)
        held = [s for s in symbols if s in banked.columns]
        if held:
            prices = splice_banked(banked[held], prices, BANKED_OVERLAP_END)
    return prices.loc[start:]


def content_is_stale(df: pd.DataFrame, asset_class: str = "equity") -> bool:
    """True when the latest settled bar is older than expected.

    Catches source publishing delays where the cache file is mtime-fresh
    but the actual data has a gap (the C10 pattern).

    crypto (24/7): latest settled bar should be >= yesterday UTC.
    equity (M-F): latest bar must be the last completed NYSE session. The
    old "within 4 calendar days" rule let a cache written before the close
    (today's row dropped as unsettled) sit TTL-fresh with yesterday missing
    — on 2026-10-20 the scheduler couldn't find its grid bar (HISTORY.md).
    """
    if len(df) < 2:
        return True
    latest = pd.Timestamp(df.index[-1])
    if latest.tzinfo is not None:
        latest = latest.tz_localize(None)
    if asset_class == "equity":
        # Equity caches hold settled rows only (drop_unsettled_equity_rows),
        # so a row dated today IS today's close. The crypto-era "a row dated
        # today must be a forming bar, step back one" logic below made every
        # post-close caller re-download the whole panel (2026-10-20 evening).
        from data.trading_dates import last_completed_session
        return latest < pd.Timestamp(last_completed_session())
    today_utc = pd.Timestamp.now(tz="UTC").normalize()
    if today_utc.tzinfo is not None:
        today_utc = today_utc.tz_localize(None)
    if latest >= today_utc:
        latest = pd.Timestamp(df.index[-2])
        if latest.tzinfo is not None:
            latest = latest.tz_localize(None)
    return latest < today_utc - pd.Timedelta(days=1)


def download_and_cache(
    symbols: list[str],
    start: str = ETF_CACHE_FLOOR,
    end: str | None = None,
    cache_name: str = "prices",
    max_age_hours: int = 16,
    force_refresh: bool = False,
) -> pd.DataFrame:
    """Prices with a parquet cache. force_refresh skips read but still writes on success."""
    cache_path = DATA_DIR / "raw" / f"{cache_name}.parquet"

    def from_cache(note: str = "") -> pd.DataFrame | None:
        if not cache_path.exists():
            return None
        if (time.time() - cache_path.stat().st_mtime) / 3600 >= max_age_hours:
            return None
        cached = pd.read_parquet(cache_path)
        # Extra columns = prior bad write (concurrent-download contamination); treat as corrupt.
        extras = set(cached.columns) - set(symbols)
        if len(cached) == 0:
            print(f"Cache {cache_path.name} has 0 rows — refreshing{note}")
        elif extras:
            print(f"Cache {cache_path.name} has unexpected columns {sorted(extras)} — refreshing{note}")
        elif cached.index[0] > pd.Timestamp(ETF_CACHE_FLOOR) + pd.Timedelta(days=7):
            # A truncated frame already on disk must not live out its TTL.
            print(f"Cache {cache_path.name} starts {cached.index[0].date()} (floor 2005) — truncated, refreshing{note}")
        elif all(s in cached.columns for s in symbols):
            if not content_is_stale(cached):
                print(f"Loaded {len(cached)} rows from cache: {cache_path}{note}")
                return cached[symbols]
            if refreshed_recently(cache_path):
                print(f"Cache {cache_path.name} lacks the last session but was refreshed "
                      f"<{STALE_RETRY_MINUTES} min ago (source not published yet) — reusing{note}")
                return cached[symbols]
            print(f"Cache {cache_path.name} content is stale — refreshing{note}")
        return None

    if not force_refresh:
        hit = from_cache()
        if hit is not None:
            return hit

    # end-bounded requests bypass the cache write — a right-truncated frame
    # must never become the shared cache.
    if end is not None:
        print(f"Downloading {len(symbols)} symbols from {start} to {end} (no cache write)...")
        return download_prices(symbols, start=start, end=end)

    with _REFRESH_LOCK:
        if not force_refresh:
            hit = from_cache(" (after waiting on refresh)")
            if hit is not None:
                return hit

        # Download from the floor of (caller start, 2005) so a short-lookback
        # caller can never truncate the shared cache for everyone else.
        # 2026-08-10: the Monday scorecard cron's run_portfolio(start≈2023) hit
        # a TTL-expired etf_prices and rewrote it as 903 rows (was 5420 from
        # 2005); every 2010-start backtest then silently ran on 2023+ data.
        # Callers receive the full frame on cache hits too (`start` was never
        # a slice), so the download path returns full history as well.
        dl_start = min(start, ETF_CACHE_FLOOR)
        print(f"Downloading {len(symbols)} symbols from Alpaca SIP + banked history ({dl_start}+)...")
        prices = download_prices(symbols, start=dl_start)

        from data.plausibility import assert_plausible_df
        assert_plausible_df(prices)

        from data.trading_dates import drop_unsettled_equity_rows
        prices = drop_unsettled_equity_rows(prices)
        write_parquet_atomic(prices, cache_path)
        print(f"Cached {len(prices)} rows to: {cache_path}")
        return prices


def get_returns(prices: pd.DataFrame, periods: int = 1) -> pd.DataFrame:
    return prices.pct_change(periods).dropna()


# Default universe from strategies.yaml
DEFAULT_UNIVERSE = ["SPY", "QQQ", "IWM", "EFA", "EEM", "TLT", "GLD", "DBC"]

# Expanded universe — adds US sector ETFs for better cross-sectional dispersion
SECTOR_ETFS = ["XLK", "XLF", "XLE", "XLV", "XLI", "XLP", "XLU", "XLY", "XLRE"]
EXPANDED_UNIVERSE = DEFAULT_UNIVERSE + SECTOR_ETFS
