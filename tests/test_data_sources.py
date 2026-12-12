"""Data sources after the 2026-12-11 Yahoo removal.

- No module imports yfinance, and it is not a dependency.
- The ETF panel is Alpaca + the banked pre-2016 segment.
- A refresh that comes back still content-stale is reused for
  STALE_RETRY_MINUTES instead of re-downloaded by every caller, and
  concurrent callers share one refresh (the 2026-12-11 dashboard burst:
  25 ETF-panel and 42 VIX downloads per page load).
- Crypto caches carrying the retired BNB column still load and refresh.
"""

import os
import re
import threading
import time
from pathlib import Path

import pandas as pd
import pytest

import data.alpaca_equity_bars as aeb
import data.pipeline as pipeline
import data.plausibility as plausibility
import data.trading_dates as td

ROOT = Path(__file__).resolve().parent.parent
SKIP_DIRS = {".venv", "node_modules", "__pycache__", ".git"}


def test_no_module_imports_yfinance():
    pattern = re.compile(r"^\s*(import yfinance|from yfinance)|\byf\.[A-Za-z_]+\(", re.M)
    offenders = [
        str(p.relative_to(ROOT))
        for p in ROOT.rglob("*.py")
        if not SKIP_DIRS & set(p.relative_to(ROOT).parts) and pattern.search(p.read_text(errors="ignore"))
    ]
    assert offenders == []


def test_yfinance_is_not_a_dependency():
    assert "yfinance" not in (ROOT / "pyproject.toml").read_text()


@pytest.fixture
def etf_env(tmp_path, monkeypatch):
    """ETF panel against a temp data dir; the cache always lacks 2026-12-11."""
    banked_idx = pd.bdate_range("2005-01-03", "2016-03-31")
    banked = pd.DataFrame({"SPY": 100.0, "TLT": 50.0}, index=banked_idx)
    (tmp_path / "banked").mkdir()
    banked.to_parquet(tmp_path / "banked" / "etf_pre2016.parquet")
    monkeypatch.setattr(pipeline, "DATA_DIR", tmp_path)
    monkeypatch.setattr(pipeline, "ETF_BANKED", tmp_path / "banked" / "etf_pre2016.parquet")
    monkeypatch.setattr(td, "last_completed_session", lambda: "2026-12-11")
    monkeypatch.setattr(td, "equity_session_closed_today", lambda: True)
    monkeypatch.setattr(plausibility, "assert_plausible_df", lambda df: None)

    calls = {"n": 0}
    fresh_idx = pd.bdate_range("2016-01-04", "2026-12-10")

    def fake_closes(symbols, start, end=None, min_coverage=0.95):
        calls["n"] += 1
        time.sleep(0.05)
        return pd.DataFrame({s: 200.0 for s in symbols}, index=fresh_idx)

    monkeypatch.setattr(aeb, "get_equity_closes", fake_closes)
    return tmp_path / "raw" / "etf_prices.parquet", calls


def _age(path: Path, minutes: float) -> None:
    t = time.time() - minutes * 60
    os.utime(path, (t, t))


def test_etf_panel_splices_banked_history(etf_env):
    cache, calls = etf_env
    df = pipeline.download_and_cache(["SPY", "TLT"], cache_name="etf_prices")
    assert calls["n"] == 1 and cache.exists()
    assert df.index[0] == pd.Timestamp("2005-01-03")
    # banked rescaled to the Alpaca level over the 2016 Q1 overlap (ratio 2)
    assert df.loc["2010-06-01", "SPY"] == pytest.approx(200.0)
    assert df.loc["2010-06-01", "TLT"] == pytest.approx(200.0)


def test_stale_cache_refreshed_minutes_ago_is_reused(etf_env):
    cache, calls = etf_env
    pipeline.download_and_cache(["SPY", "TLT"], cache_name="etf_prices")
    for _ in range(5):
        pipeline.download_and_cache(["SPY", "TLT"], cache_name="etf_prices")
    assert calls["n"] == 1  # the source lacks 2026-12-11; re-asking can't help

    _age(cache, pipeline.STALE_RETRY_MINUTES + 1)
    pipeline.download_and_cache(["SPY", "TLT"], cache_name="etf_prices")
    assert calls["n"] == 2  # window passed: one retry


def test_concurrent_callers_share_one_refresh(etf_env):
    cache, calls = etf_env
    pipeline.download_and_cache(["SPY", "TLT"], cache_name="etf_prices")
    _age(cache, pipeline.STALE_RETRY_MINUTES + 1)
    calls["n"] = 0
    threads = [
        threading.Thread(target=pipeline.download_and_cache, args=(["SPY", "TLT"],), kwargs={"cache_name": "etf_prices"})
        for _ in range(8)
    ]
    for t in threads:
        t.start()
    for t in threads:
        t.join()
    assert calls["n"] == 1


def test_vix_stale_cache_refreshed_minutes_ago_is_reused(tmp_path, monkeypatch):
    import data.cboe as cboe
    import data.sp500 as sp500

    monkeypatch.setattr(sp500, "DATA_DIR", tmp_path)
    monkeypatch.setattr(td, "last_completed_session", lambda: "2026-12-11")
    (tmp_path / "raw").mkdir()
    idx = pd.bdate_range("2026-01-02", "2026-12-10")
    pd.DataFrame({"VIX": 20.0}, index=idx).to_parquet(tmp_path / "raw" / "vix.parquet")

    def no_download(name):
        raise AssertionError("re-downloaded a cache refreshed minutes ago")

    monkeypatch.setattr(cboe, "fetch_cboe_index", no_download)
    vix = sp500.download_vix()
    assert vix.index[-1] == pd.Timestamp("2026-12-10")


def _crypto_frame(columns, end) -> pd.DataFrame:
    idx = pd.date_range(end=end, periods=30, freq="D")
    return pd.DataFrame({c: 100.0 for c in columns}, index=idx)


def test_crypto_cache_with_retired_bnb_column_loads(tmp_path, monkeypatch):
    import data.crypto as crypto

    monkeypatch.setattr(crypto, "DATA_DIR", tmp_path)
    (tmp_path / "raw").mkdir()
    yesterday = pd.Timestamp.now(tz="UTC").normalize().tz_localize(None) - pd.Timedelta(days=1)
    _crypto_frame(crypto.CRYPTO_UNIVERSE + ["BNB-USD"], yesterday).to_parquet(tmp_path / "raw" / "crypto_prices.parquet")

    out = crypto.download_crypto_prices()
    assert "BNB-USD" not in out.columns
    assert list(out.columns) == crypto.CRYPTO_UNIVERSE


def test_crypto_refresh_keeps_banked_history_when_bnb_present(tmp_path, monkeypatch):
    import data.alpaca_crypto_bars as acb
    import data.crypto as crypto

    monkeypatch.setattr(crypto, "DATA_DIR", tmp_path)
    monkeypatch.setattr(plausibility, "assert_plausible_df", lambda df: None)
    (tmp_path / "raw").mkdir()
    cache = tmp_path / "raw" / "crypto_prices.parquet"
    _crypto_frame(crypto.CRYPTO_UNIVERSE + ["BNB-USD"], "2026-01-31").to_parquet(cache)
    _age(cache, 60)

    yesterday = pd.Timestamp.now(tz="UTC").normalize().tz_localize(None) - pd.Timedelta(days=1)
    monkeypatch.setattr(acb, "get_crypto_bars", lambda symbols, start: _crypto_frame(symbols, yesterday))

    out = crypto.download_crypto_prices()
    assert list(out.columns) == crypto.CRYPTO_UNIVERSE
    assert "BNB-USD" not in pd.read_parquet(cache).columns
