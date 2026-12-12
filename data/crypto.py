"""
Crypto Data Pipeline — Price data for crypto momentum strategies.

Caches daily crypto closes to parquet (consistent with data/sp500.py) and
maps symbols between the dash form the caches and strategies use (BTC-USD)
and Alpaca's slash form (BTC/USD). Every bar inside a coin's Alpaca listing
range is Alpaca-sourced (since 2026-08-13), with banked history filling
earlier dates (Alpaca floor 2021+, ragged per coin); settled bars only.
See DATA_SOURCES.md.
"""

import pandas as pd
from pathlib import Path

DATA_DIR = Path(__file__).parent

# 8-coin universe, backtest = live. BNB-USD was dropped 2026-12-11: Alpaca
# doesn't list it (HISTORY.md C11) and Yahoo, its only feed, is gone.
CRYPTO_UNIVERSE = [
    "BTC-USD", "ETH-USD", "SOL-USD", "ADA-USD",
    "AVAX-USD", "LINK-USD", "DOT-USD", "XRP-USD",
]
LIVE_CRYPTO_UNIVERSE = list(CRYPTO_UNIVERSE)
# Columns older caches/backups still carry; dropped on read, never an error.
_RETIRED_COINS = ["BNB-USD"]

# Dash form ↔ Alpaca slash form
DASH_TO_ALPACA = {s: s.replace("-", "/") for s in CRYPTO_UNIVERSE}
ALPACA_TO_DASH = {v: k for k, v in DASH_TO_ALPACA.items()}


def to_alpaca_symbol(symbol: str) -> str:
    """Dash form to Alpaca form. 'BTC-USD' → 'BTC/USD'."""
    return DASH_TO_ALPACA.get(symbol, symbol.replace("-", "/"))


def to_dash_symbol(alpaca_symbol: str) -> str:
    """Alpaca form to dash form. 'BTC/USD' → 'BTC-USD'."""
    return ALPACA_TO_DASH.get(alpaca_symbol, alpaca_symbol.replace("/", "-"))


def _read_cache(path: Path) -> pd.DataFrame:
    return pd.read_parquet(path).drop(columns=_RETIRED_COINS, errors="ignore")


# Alpaca's position list returns crypto symbols without a slash (e.g. `BTCUSD`),
# but orders and price quotes use the slashed form (`BTC/USD`). This map
# normalizes the position form to the order form so the rebalance diff engine
# doesn't treat `BTCUSD` and `BTC/USD` as two different assets.
_ALPACA_POSITION_TO_ORDER = {s.replace("/", ""): s for s in DASH_TO_ALPACA.values()}


def normalize_alpaca_position_symbol(symbol: str) -> str:
    """Normalize Alpaca's position-API crypto symbol to the order-API form.

    'BTCUSD' → 'BTC/USD'. Non-crypto symbols pass through unchanged.
    """
    return _ALPACA_POSITION_TO_ORDER.get(symbol, symbol)


def _drop_unsettled(df: pd.DataFrame) -> pd.DataFrame:
    """Drop today's forming bar and any future-dated rows (UTC-day basis).

    The cache stores settled bars only (since 2026-08-13). Alpaca includes
    the current UTC day's partial bar in responses; a partial written to
    the cache becomes a wrong "settled" value forever (the C9 contamination
    class).
    """
    today_utc = pd.Timestamp.now(tz="UTC").normalize().tz_localize(None)
    return df.loc[df.index < today_utc]


def download_crypto_prices(
    symbols: list[str] | None = None,
    start: str = "2020-01-01",
    end: str | None = None,
    force_refresh: bool = False,
) -> pd.DataFrame:
    """Daily crypto close prices: Alpaca-sourced where Alpaca has bars,
    banked history everywhere else (see DATA_SOURCES.md 2026-08-13).

    On refresh, every bar inside a coin's Alpaca listing range is (re)written
    from Alpaca — self-healing, settled bars only. Dates before a coin's
    Alpaca listing keep the banked values already in the cache, which can't
    be re-downloaded: a missing/corrupt cache is restored from backup.

    Args:
        symbols: Dash-form tickers (default: CRYPTO_UNIVERSE)
        start: Start date
        end: End date (None = today)

    Returns:
        DataFrame with DatetimeIndex, one column per crypto
    """
    import time

    # Clamp to the crypto-universe data floor. Several 9-coin universe
    # members launched 2016-2021, so a pre-2020 fetch returns sparse data
    # that gets dropped by the 50% coverage gate — silently shrinking the
    # universe to 2 coins. (BTC uses a separate 2018 floor in download_btc_prices.)
    if start < "2020-01-01":
        print(f"download_crypto_prices: clamping start {start} → 2020-01-01")
        start = "2020-01-01"

    cache_path = DATA_DIR / "raw" / "crypto_prices.parquet"
    max_age_hours = 16

    if symbols is None:
        symbols = CRYPTO_UNIVERSE

    if not force_refresh and cache_path.exists():
        age_hours = (time.time() - cache_path.stat().st_mtime) / 3600
        if age_hours < max_age_hours:
            prices = _read_cache(cache_path)
            # Schema check — cache must only contain tickers from the
            # crypto universe. 2026-04-22 corruption left [XLE, ^VIX] here
            # from concurrent-download cross-contamination; a read-time
            # refusal would have stopped the bad rebalance preview.
            extras = set(prices.columns) - set(CRYPTO_UNIVERSE)
            if len(prices) == 0:
                print("Crypto cache has 0 rows — refreshing")
            elif extras:
                print(
                    f"Crypto cache has non-crypto tickers {sorted(extras)} "
                    f"— refreshing"
                )
            else:
                from data.pipeline import content_is_stale, refreshed_recently
                if content_is_stale(prices, asset_class="crypto") and not refreshed_recently(cache_path):
                    print("Crypto cache content is stale — refreshing")
                else:
                    present = [s for s in symbols if s in prices.columns]
                    print(f"Loaded crypto prices from cache: {prices.shape[0]} rows, {len(present)} coins")
                    return prices[present]
        else:
            print(f"Crypto cache is {age_hours:.1f}h old (>{max_age_hours}h) — refreshing...")

    if end is not None:
        # end-bounded requests serve a slice of the shared cache — never a
        # separate download, and never a cache write (a right-truncated
        # frame must never become the shared cache).
        prices = download_crypto_prices(
            symbols=symbols, start="2020-01-01", force_refresh=force_refresh
        )
        return prices.loc[start:end]

    # --- Refresh: banked history + Alpaca overwrite -----------------------
    from data.alpaca_crypto_bars import get_crypto_bars
    from data.pipeline import write_parquet_atomic
    from data.plausibility import assert_plausible_df

    # Banked history = the existing cache minus any unsettled tail. Read it
    # even under force_refresh — force refreshes the Alpaca region, it does
    # not discard pre-Alpaca history (which Alpaca cannot re-supply: per-coin
    # listing floors are ragged, e.g. ADA relisted 2026-02, XRP 2024-01).
    banked = pd.DataFrame()
    if cache_path.exists():
        old = _read_cache(cache_path)
        if len(old) > 0 and not (set(old.columns) - set(CRYPTO_UNIVERSE)):
            banked = _drop_unsettled(old)

    if len(banked) == 0:
        raise RuntimeError(
            f"{cache_path} missing/corrupt — the pre-Alpaca crypto history is banked "
            f"in this file and can't be re-downloaded; restore it from backup."
        )

    print(f"Refreshing crypto cache from Alpaca ({len(LIVE_CRYPTO_UNIVERSE)} coins) over banked history...")
    alpaca = _drop_unsettled(get_crypto_bars(list(LIVE_CRYPTO_UNIVERSE), start="2021-01-01"))
    missing = set(LIVE_CRYPTO_UNIVERSE) - set(alpaca.columns)
    if missing:
        raise RuntimeError(
            f"Alpaca returned no bars for {sorted(missing)} — refusing to write crypto cache"
        )

    # Precedence: Alpaca > banked. combine_first aligns on the union index,
    # so per-coin Alpaca listing gaps fall through to banked.
    prices = alpaca.combine_first(banked)
    prices = prices.sort_index().ffill(limit=3)
    prices.index.name = "Date"

    print(f"Date range: {prices.index[0].date()} to {prices.index[-1].date()} ({prices.shape[1]} coins)")

    # Plausibility guard. Columns without a band (most of the universe)
    # pass silently; BTC-USD / ETH-USD raise loudly if wrong.
    assert_plausible_df(prices)

    write_parquet_atomic(prices, cache_path)
    print(f"Cached to {cache_path}")

    # Same subset contract as the cache-hit path.
    present = [s for s in symbols if s in prices.columns]
    return prices[present]


def download_btc_prices(
    start: str = "2018-01-01", force_refresh: bool = False
) -> pd.Series:
    """Download BTC close prices for the BTC trend filter.

    Analogous to data/sp500.py download_vix() — single-ticker cache.

    Args:
        start: Start date (needs history for 200-day MA warmup)
        force_refresh: If True, skip cache read and re-fetch from Alpaca.
            Used by filter_check.py so the BTC filter is never evaluated on
            a stale cached price.

    Returns:
        Series of BTC/USD closing prices
    """
    import time

    # Clamp to project floor (plausibility band + IS validation anchor at 2018).
    if start < "2018-01-01":
        print(f"download_btc_prices: clamping start {start} → 2018-01-01")
        start = "2018-01-01"

    cache_path = DATA_DIR / "raw" / "btc_prices.parquet"
    max_age_hours = 16

    if not force_refresh and cache_path.exists():
        age_hours = (time.time() - cache_path.stat().st_mtime) / 3600
        if age_hours < max_age_hours:
            cached_df = pd.read_parquet(cache_path)
            # Schema check — file must contain exactly the BTC-USD column.
            if len(cached_df) == 0:
                print("BTC cache has 0 rows — refreshing")
            elif list(cached_df.columns) != ["BTC-USD"]:
                print(
                    f"BTC cache has unexpected columns {list(cached_df.columns)} "
                    f"— refreshing"
                )
            else:
                btc = cached_df.squeeze()
                # Read-time plausibility check — catches silent cache corruption.
                from data.plausibility import assert_plausible, PlausibilityError
                try:
                    btc_check = btc.copy()
                    btc_check.name = "BTC-USD"
                    assert_plausible(btc_check, "BTC-USD")
                except PlausibilityError as e:
                    print(f"BTC cache failed plausibility ({e}) — refreshing")
                else:
                    from data.pipeline import content_is_stale, refreshed_recently
                    if content_is_stale(cached_df, asset_class="crypto") and not refreshed_recently(cache_path):
                        print("BTC cache content is stale — refreshing")
                    else:
                        print(f"Loaded BTC prices from cache: {len(btc)} rows")
                        return btc
        else:
            print(f"BTC cache is {age_hours:.1f}h old (>{max_age_hours}h) — refreshing...")

    # --- Refresh: banked history + Alpaca overwrite (see download_crypto_prices) ---
    from data.alpaca_crypto_bars import get_btc_bars
    from data.pipeline import write_parquet_atomic
    from data.plausibility import assert_plausible

    banked = pd.DataFrame()
    if cache_path.exists():
        old = pd.read_parquet(cache_path)
        if len(old) > 0 and list(old.columns) == ["BTC-USD"]:
            banked = _drop_unsettled(old)

    if len(banked) == 0:
        raise RuntimeError(
            f"{cache_path} missing/corrupt — the pre-2021 BTC history is banked in this "
            f"file and can't be re-downloaded; restore it from backup."
        )

    print("Refreshing BTC cache from Alpaca over banked history...")
    fresh = _drop_unsettled(get_btc_bars(start="2021-01-01").to_frame())

    btc_df = fresh.combine_first(banked).sort_index()
    btc_df.index.name = "Date"
    btc = btc_df["BTC-USD"]

    assert_plausible(btc, "BTC-USD")

    write_parquet_atomic(btc_df, cache_path)
    print(f"Cached BTC prices: {len(btc)} rows")

    return btc
