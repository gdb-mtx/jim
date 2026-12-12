"""AlpacaBroker's HTTP session: timeouts and a readable outage error.

alpaca-trade-api sets no timeout. During Alpaca's 2026-12-12 maintenance
every call hung ~75s on a silently dropped connect, and the dashboard
showed a generic "check the backend and credentials" banner.
"""

import pytest
import requests
from requests.adapters import BaseAdapter

from execution.alpaca_broker import AlpacaBroker, AlpacaUnreachable, _AlpacaSession


class _FailingTransport(BaseAdapter):
    """Records the timeout each request was sent with, then raises `exc`."""

    def __init__(self, exc):
        super().__init__()
        self.exc = exc
        self.timeouts = []

    def send(self, request, timeout=None, **kwargs):
        self.timeouts.append(timeout)
        raise self.exc

    def close(self):
        pass


def _session_failing_with(exc):
    session = _AlpacaSession()
    transport = _FailingTransport(exc)
    session.mount("https://", transport)
    return session, transport


def test_get_times_out_fast_with_a_readable_error():
    session, transport = _session_failing_with(requests.ConnectTimeout("dropped"))
    with pytest.raises(AlpacaUnreachable, match=r"paper-api\.alpaca\.markets: ConnectTimeout"):
        session.request("GET", "https://paper-api.alpaca.markets/v2/account")
    assert transport.timeouts == [(5, 30)]


def test_write_gets_no_read_timeout_and_keeps_its_raw_error():
    # A POST that fails after sending may have placed the order: never
    # cut it off mid-read, never relabel its error as "unreachable".
    session, transport = _session_failing_with(requests.ConnectionError("reset"))
    with pytest.raises(requests.ConnectionError) as info:
        session.request("POST", "https://paper-api.alpaca.markets/v2/orders", json={})
    assert not isinstance(info.value, AlpacaUnreachable)
    assert transport.timeouts == [(5, None)]


def test_broker_uses_the_session(monkeypatch):
    monkeypatch.setenv("ALPACA_API_KEY", "test")
    monkeypatch.setenv("ALPACA_SECRET_KEY", "test")
    assert isinstance(AlpacaBroker(account=1).api._session, _AlpacaSession)
