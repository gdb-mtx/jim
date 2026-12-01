"""Research-path portfolio code — backtest runners + vol-scaling math.

Split out from strategies/portfolio.py per DEPLOYMENT_PLAN.md §Phase 0. This
module is the laptop-only research surface: runs full per-strategy backtests,
applies SPY/BTC trend filters and vol-scaling to historical return series,
and combines accounts into the live-book composite.

May import from strategies.portfolio_config (one-way). Live code paths
(execution/, scripts/filter_check.py, api/routes/) MUST NOT import from here.
"""

import numpy as np
import pandas as pd

from data.pipeline import download_and_cache, EXPANDED_UNIVERSE
from data.sp500 import download_sp500_prices, download_vix
from data.crypto import download_crypto_prices, download_btc_prices, LIVE_CRYPTO_UNIVERSE
from strategies.portfolio_config import (
    PORTFOLIOS,
    ETF_STRATEGIES,
    STOCK_STRATEGIES,
    CRYPTO_STRATEGIES,
    compute_spy_trend_filter,
    compute_btc_trend_filter,
)


def _generate_strategy_returns(
    strategy_id: str,
    etf_prices: pd.DataFrame,
    stock_prices: pd.DataFrame | None = None,
    vix: pd.Series | None = None,
    crypto_prices: pd.DataFrame | None = None,
    btc_prices: pd.Series | None = None,
    apply_costs: bool = True,
    strategy_params: dict | None = None,
    gross_out: dict | None = None,
) -> pd.Series:
    """Generate returns for a single strategy, net of transaction costs.

    `gross_out` (optional dict) receives {strategy_id: invested fraction of
    equity per day} (sum of the weights held that day), so the vol overlay
    can charge financing only on real borrowing.

    C6 fix 2026-04-21: computes signals + returns inline (instead of calling
    `strategy.generate_returns`) so the signal DataFrame is available to
    price-in per-rebalance slippage / bid-ask via `apply_transaction_costs`.
    Set `apply_costs=False` to recover the pre-C6 gross-return behavior
    (useful for calibration / stress tests).

    `strategy_params` (research only): optional {strategy_id: {kwargs}} forwarded
    to the strategy constructor. A "market_caps" entry is injected via
    set_market_caps() rather than the constructor. Default None → unchanged
    live behavior.
    """
    params = dict((strategy_params or {}).get(strategy_id, {}))
    market_caps = params.pop("market_caps", None)

    if strategy_id in CRYPTO_STRATEGIES:
        strategy = CRYPTO_STRATEGIES[strategy_id](**params)
        if btc_prices is not None:
            strategy.set_btc(btc_prices)
        prices_df = crypto_prices
    elif strategy_id in STOCK_STRATEGIES:
        strategy = STOCK_STRATEGIES[strategy_id](**params)
        if vix is not None:
            strategy.set_vix(vix)
        if market_caps is not None and hasattr(strategy, "set_market_caps"):
            strategy.set_market_caps(market_caps)
        prices_df = stock_prices
    else:
        strategy = ETF_STRATEGIES[strategy_id](**params)
        prices_df = etf_prices

    signals = strategy.generate_signals(prices_df)
    asset_returns = prices_df.pct_change()
    returns = (signals.shift(1) * asset_returns).sum(axis=1).dropna()

    if apply_costs:
        from backtesting.costs import apply_transaction_costs, cost_bps_for_strategy
        returns = apply_transaction_costs(
            returns, signals, cost_bps_for_strategy(strategy_id)
        )

    # Trim warmup
    non_zero = returns[returns != 0]
    if len(non_zero) > 0:
        returns = returns.loc[non_zero.index[0]:]

    if gross_out is not None:
        gross_out[strategy_id] = signals.shift(1).abs().sum(axis=1).reindex(returns.index)
    return returns


def apply_vol_scaling(
    returns: pd.Series,
    vol_target: float = 0.15,
    vol_halflife: int = 21,
    scalar_floor: float = 0.5,
    scalar_cap: float = 1.0,
    borrow_rate_annual: float = 0.055,
    scalar_out: dict | None = None,
    gross: pd.Series | None = None,
) -> pd.Series:
    """Apply volatility-scaling overlay to portfolio returns.

    Scales exposure inversely to recent realized volatility. When the market
    is calm, take more risk. When turbulent, take less.

    Academic basis:
    - Moreira & Muir (2017): "Volatility-Managed Portfolios"
      Scaling by inverse vol adds +0.1-0.3 Sharpe because high-vol periods
      do not compensate with proportionally higher returns.
    - Barroso & Santa-Clara (2015): Vol-scaling on momentum eliminates crashes.

    Args:
        returns: Daily strategy returns
        vol_target: Target annualized vol (0.15 = 15%)
        vol_halflife: EWMA half-life in days for vol estimation
        scalar_floor: Minimum exposure (0.5 = never below 50%)
        scalar_cap: Maximum exposure. 1.0 = no leverage; >1.0 extends into
                    Reg-T margin in calm regimes (equity accounts only —
                    Alpaca crypto is non-marginable and stays capped at 1.0
                    in the live path).
        borrow_rate_annual: Financing cost on the margined portion: exposure
                    above 100% of equity. Added 2026-08-12 — before this,
                    leverage was modeled as free, flattering every
                    scalar_cap > 1.0. ~Fed funds + broker spread. Set 0.0
                    for gross runs.
        scalar_out: Optional dict; receives {"scalar": <applied series>,
                    "scalar_next": <scalar for the upcoming day>}. The live
                    path reads scalar_next so live sizing IS the backtest
                    computation (semantic parity by construction).
        gross: Invested fraction of equity before scaling (sum of the
                    weights held), aligned to `returns`. Financing is
                    charged on (gross x scalar - 1)+. None = fully invested,
                    so the charge is (scalar - 1)+, the pre-2026-11-30 model.
                    That model billed A1 (20-50% invested, so it almost never
                    borrows) about 2.7pp a year of interest it never paid
                    (docs/research/A1_REVIEW_NOV2026.md).

    Returns:
        Vol-scaled daily returns, net of financing on the levered portion
    """
    # EWMA realized vol (responds faster to regime changes than rolling window)
    ewma_var = returns.ewm(halflife=vol_halflife).var()
    realized_vol = np.sqrt(ewma_var) * np.sqrt(252)

    # Scalar: target / realized, capped
    scalar = vol_target / realized_vol.replace(0, np.nan)
    scalar = scalar.clip(lower=scalar_floor, upper=scalar_cap)

    if scalar_out is not None:
        # Unshifted last value = vol through the latest settled bar = the
        # scalar the backtest would apply to the NEXT day. Live rebalances
        # read this for the upcoming period.
        scalar_out["scalar_next"] = float(scalar.iloc[-1])
        scalar_out["realized_vol"] = float(realized_vol.iloc[-1])

    # Lag by 1 day (use yesterday's vol estimate for today's sizing)
    scalar = scalar.shift(1).fillna(1.0)
    if scalar_out is not None:
        scalar_out["scalar"] = scalar

    # Financing drag on the margined portion, charged daily
    invested = 1.0 if gross is None else gross.reindex(returns.index).fillna(1.0)
    borrow_drag = (invested * scalar - 1.0).clip(lower=0.0) * (borrow_rate_annual / 252)

    return returns * scalar - borrow_drag


def run_portfolio(
    portfolio_id: str,
    start: str = "2010-01-01",
    end: str | None = None,
    apply_costs: bool = True,
    strategy_params: dict | None = None,
    stages_out: dict | None = None,
) -> tuple[str, pd.Series]:
    """Run a combined portfolio and return (name, returns Series).

    Args:
        portfolio_id: Key into PORTFOLIOS dict
        start: Backtest start date
        end: Backtest end date (optional)
        apply_costs: Apply per-strategy transaction costs (C6 fix 2026-04-21).
            Default True — sim/live parity. Set False for gross-return
            calibration runs.
        strategy_params: Research-only {strategy_id: {kwargs}} forwarded to the
            component strategy (e.g. weighting_scheme, market_caps). Default
            None → unchanged live behavior.

    Returns:
        Tuple of (portfolio_name, combined_returns_series)
    """
    config = PORTFOLIOS[portfolio_id]
    weights = config["weights"]
    use_spy_filter = config["spy_filter"]
    use_btc_filter = config.get("btc_filter", False)
    use_vol_scaling = config.get("vol_scaling", False)
    vol_scaling_params = config.get("vol_scaling_params", {})

    # Load data
    # The ETF panel is yfinance-backed research data (the one yfinance cache
    # kept, 2026-10-20); load it only when a component strategy trades it.
    etf_prices = None
    if any(sid not in STOCK_STRATEGIES and sid not in CRYPTO_STRATEGIES for sid in weights):
        symbols = EXPANDED_UNIVERSE + ["SHY"]
        etf_prices = download_and_cache(symbols, start=start, end=end, cache_name="etf_prices")

    stock_prices = None
    vix = None
    if any(sid in STOCK_STRATEGIES for sid in weights):
        stock_prices = download_sp500_prices(start=start)
        vix = download_vix()

    crypto_prices = None
    btc_prices = None
    if any(sid in CRYPTO_STRATEGIES for sid in weights):
        crypto_prices = download_crypto_prices(start=start, symbols=LIVE_CRYPTO_UNIVERSE)
        btc_prices = download_btc_prices()

    # Generate returns for each component strategy
    strategy_returns = {}
    strategy_gross: dict = {}
    for strategy_id in weights:
        strategy_returns[strategy_id] = _generate_strategy_returns(
            strategy_id, etf_prices, stock_prices, vix, crypto_prices, btc_prices,
            apply_costs=apply_costs, strategy_params=strategy_params,
            gross_out=strategy_gross,
        )

    # Align to common dates and compute weighted blend
    aligned = pd.DataFrame(strategy_returns).dropna()
    combined = sum(aligned[sid] * w for sid, w in weights.items())
    # Invested fraction of equity before vol scaling (missing = fully
    # invested, the conservative side for the financing charge).
    gross = sum(strategy_gross[sid].reindex(aligned.index).fillna(1.0) * w for sid, w in weights.items())

    # Apply SPY trend filter. shift(1): a cross is known at D's close and
    # acted on for D+1 — the same-day version scaled D's own return by a
    # state only known at D's close. 2026-09-25: that one-day look-ahead
    # was worth +4.7pp OOS CAGR / +0.8 Calmar on A1 across 15 flips (flip
    # days are big-move days by construction). Live's 4-hourly monitor can
    # act from ~15:00 ET on D with a live price, so real behaviour sits
    # between the two; the backtest takes the conservative side.
    if use_spy_filter:
        spy_filter = compute_spy_trend_filter(start=start)
        spy_aligned = spy_filter.reindex(combined.index).ffill().shift(1).fillna(1.0)
        combined = combined * spy_aligned
        gross = gross * spy_aligned

    # Apply BTC trend filter (binary: 1.0 or 0.0), same one-day lag
    if use_btc_filter:
        btc_filter = compute_btc_trend_filter(start=start)
        btc_aligned = btc_filter.reindex(combined.index).ffill().shift(1).fillna(1.0)
        combined = combined * btc_aligned
        gross = gross * btc_aligned

    # Apply vol-scaling overlay (Moreira & Muir 2017)
    if stages_out is not None:
        stages_out["raw_returns"] = combined.copy()
        stages_out["gross"] = gross.copy()
    if use_vol_scaling:
        scalar_capture: dict | None = {} if stages_out is not None else None
        combined = apply_vol_scaling(
            combined, **vol_scaling_params, scalar_out=scalar_capture, gross=gross
        )
        if stages_out is not None:
            stages_out["vol_scaling"] = scalar_capture

    return config["name"], combined


# Live book after A3 retirement (2026-04-21): A1 + A2 + A4 at 1/3 each.
# The live book. A4 ("crypto_momentum_filtered") removed 2026-07-13 at
# retirement — its backtest remains runnable individually.
LIVE_ACCOUNT_STRATEGIES = ["sm_filtered", "trend_lowvol"]

# Equity-only core (A1 + A2) — base for A4's marginal portfolio contribution.
EQUITY_CORE_STRATEGIES = ["sm_filtered", "trend_lowvol"]


def run_equity_core(
    start: str = "2010-01-01",
    end: str | None = None,
    apply_costs: bool = True,
) -> tuple[str, pd.Series]:
    """Run the equity-only core (A1 + A2) at 50/50 on the equity calendar.

    Used as the "existing book" base when measuring A4's marginal
    portfolio contribution. Returns a 252-day-convention series.
    """
    account_returns = {}
    for pid in EQUITY_CORE_STRATEGIES:
        _, returns = run_portfolio(pid, start=start, end=end, apply_costs=apply_costs)
        account_returns[pid] = returns

    aligned = pd.DataFrame(account_returns).dropna()
    combined = aligned.mean(axis=1)
    return "Equity Core (A1 + A2)", combined


def run_combined_portfolio(
    start: str = "2010-01-01",
    end: str | None = None,
    apply_costs: bool = True,
) -> tuple[str, pd.Series]:
    """Run the full live book: LIVE_ACCOUNT_STRATEGIES equal-weight on the
    equity trading calendar (A1+A2 at 1/2 each since A4's 2026-07-13
    retirement). Any crypto member would be compounded across weekends onto
    the equity calendar (the C1 convention — retained for future successor
    sleeves). Callers annualize with periods_per_year=252.
    """
    account_returns = {}
    for pid in LIVE_ACCOUNT_STRATEGIES:
        _, returns = run_portfolio(pid, start=start, end=end, apply_costs=apply_costs)
        non_zero = returns[(returns != 0) & returns.notna()]
        if len(non_zero):
            returns = returns.loc[non_zero.index[0]:]
        account_returns[pid] = returns

    eq_cal = account_returns["sm_filtered"].index.union(
        account_returns["trend_lowvol"].index
    )
    latest_start = max(s.index[0] for s in account_returns.values())
    eq_cal = eq_cal[eq_cal >= latest_start]

    def _to_equity_calendar(r: pd.Series) -> pd.Series:
        equity_curve = (1.0 + r).cumprod()
        on_eq = equity_curve.reindex(eq_cal, method="ffill")
        return on_eq.pct_change()

    on_calendar = {k: _to_equity_calendar(v) for k, v in account_returns.items()}
    df = pd.DataFrame(on_calendar).dropna()
    combined = df.mean(axis=1)
    return "Combined Live Portfolio (A1 + A2)", combined
