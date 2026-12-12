"""Equity cache staleness is "holds the last completed NYSE session" — nothing else."""

import pandas as pd
import pytest

import data.trading_dates as td
from data.pipeline import content_is_stale


def _frame(last: str) -> pd.DataFrame:
    idx = pd.bdate_range(end=last, periods=30)
    return pd.DataFrame({"SPY": 1.0}, index=idx)


@pytest.mark.parametrize("last_completed, cache_ends, stale", [
    ("2026-10-20", "2026-10-20", False),   # after the close, cache holds today's settled row
    ("2026-10-20", "2026-10-19", True),    # after the close, yesterday only -> refresh
    ("2026-10-19", "2026-10-19", False),   # during the session, yesterday is the last completed
    ("2026-10-19", "2026-10-16", True),    # Monday intraday, cache stopped Thursday
])
def test_equity_staleness_is_last_completed_session(monkeypatch, last_completed, cache_ends, stale):
    monkeypatch.setattr(td, "last_completed_session", lambda: last_completed)
    assert content_is_stale(_frame(cache_ends), asset_class="equity") is stale


# --- The S&P panel refreshes on content alone, never on the file's age ------

import os
import time

import data.sp500 as sp500


class _Refreshing(Exception):
    """Raised where the S&P refresh would start downloading."""


def _sp500_cache(tmp_path, monkeypatch, ends: str, age_hours: float) -> None:
    (tmp_path / "raw").mkdir()
    path = tmp_path / "raw" / "sp500_prices.parquet"
    pd.DataFrame({"AAPL": 1.0}, index=pd.bdate_range("2010-01-04", ends)).to_parquet(path)
    written = time.time() - age_hours * 3600
    os.utime(path, (written, written))
    monkeypatch.setattr(sp500, "DATA_DIR", tmp_path)
    monkeypatch.setattr(td, "last_completed_session", lambda: "2026-12-11")

    def _download():
        raise _Refreshing
    monkeypatch.setattr(sp500, "get_sp500_tickers", _download)


def test_sp500_old_file_holding_the_last_session_is_served(tmp_path, monkeypatch):
    # Saturday, 72h after Friday's post-close write: nothing new to fetch.
    _sp500_cache(tmp_path, monkeypatch, ends="2026-12-11", age_hours=72)
    assert sp500.download_sp500_prices().index[-1] == pd.Timestamp("2026-12-11")


def test_sp500_cache_missing_the_last_session_refreshes(tmp_path, monkeypatch):
    _sp500_cache(tmp_path, monkeypatch, ends="2026-12-10", age_hours=1)
    with pytest.raises(_Refreshing):
        sp500.download_sp500_prices()
