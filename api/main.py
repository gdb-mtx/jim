"""FastAPI backend serving the React dashboard. Trading jobs run from cron, not from here (see AUTOMATION.md)."""

import asyncio
import logging
import time
from contextlib import asynccontextmanager

from alpaca_trade_api.rest import APIError
from fastapi import FastAPI
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import JSONResponse
from api.routes import portfolio, orders, ops
from api.research import strategies, backtests
from execution.alpaca_broker import AlpacaUnreachable

log = logging.getLogger("fire.api")


def _startup_backfill_and_snapshot():
    """Backfill equity history + take today's snapshots; runs in background thread at startup."""
    try:
        from data.snapshots import take_all_snapshots, backfill_from_alpaca

        t0 = time.time()
        for acct in (1, 2, 3, 4):
            try:
                added = backfill_from_alpaca(acct)
                if added:
                    log.info(f"Backfilled {added} rows for account {acct}")
            except Exception as e:
                log.warning(f"Backfill account {acct} failed: {e}")
        take_all_snapshots()
        log.info(f"Startup backfill + snapshots done in {time.time() - t0:.1f}s")
    except Exception as e:
        log.error(f"Startup backfill/snapshot failed: {e}", exc_info=True)

    # Log filter monitor state
    try:
        import json
        from pathlib import Path

        state_file = Path(__file__).parent.parent / "data" / "risk_state" / "filter_state.json"
        if state_file.exists():
            with open(state_file) as f:
                state = json.load(f)
            spy_label = "BULLISH" if state.get("spy_scalar") == 1.0 else "DEFENSIVE"
            btc_label = "BULLISH" if state.get("btc_scalar") == 1.0 else "CASH"
            log.info(
                f"Filter monitor state: SPY={spy_label} ({state.get('spy_scalar')}), "
                f"BTC={btc_label} ({state.get('btc_scalar')}), "
                f"last checked {state.get('last_checked', 'never')}"
            )
        else:
            log.info("Filter monitor: no state file (run scripts/filter_check.py to initialize)")
    except Exception:
        pass


@asynccontextmanager
async def lifespan(app: FastAPI):
    """Startup: backfill in background. No in-process scheduler — A4 rebalance is launchd-fired."""
    loop = asyncio.get_event_loop()
    loop.run_in_executor(None, _startup_backfill_and_snapshot)
    yield


app = FastAPI(title="Jim Trading API", version="0.1.0", lifespan=lifespan)


@app.middleware("http")
async def log_mutating_requests(request, call_next):
    """Log start/end of non-GET requests so slow or client-aborted calls
    leave a trace. Uvicorn's access log only records *completed* requests —
    a preview aborted by the browser vanishes entirely (2026-07-21 incident:
    a 20s frontend timeout presented as a silent hang for a whole morning).
    """
    if request.method == "GET":
        return await call_next(request)
    started = time.monotonic()
    path = request.url.path
    log.info(f"--> {request.method} {path} started")
    try:
        response = await call_next(request)
    except asyncio.CancelledError:
        log.warning(f"<-- {request.method} {path} ABORTED by client after {time.monotonic() - started:.1f}s")
        raise
    except Exception:
        log.exception(f"<-- {request.method} {path} FAILED after {time.monotonic() - started:.1f}s")
        raise
    log.info(f"<-- {request.method} {path} {response.status_code} in {time.monotonic() - started:.1f}s")
    return response


# Alpaca failures reach the dashboard as readable JSON. A handler registered
# for an exception class runs inside CORSMiddleware; an unhandled 500 doesn't,
# so the browser would hide it behind a bare "Failed to fetch".
@app.exception_handler(AlpacaUnreachable)
async def alpaca_unreachable(request, exc):
    return JSONResponse(status_code=503, content={"detail": str(exc)})


@app.exception_handler(APIError)
async def alpaca_api_error(request, exc):
    return JSONResponse(status_code=502, content={"detail": f"Alpaca error ({exc.status_code}): {exc}"})


app.add_middleware(
    CORSMiddleware,
    allow_origins=["http://localhost:5174"],  # Vite dev server
    allow_credentials=True,
    allow_methods=["*"],
    allow_headers=["*"],
)

app.include_router(portfolio.router, prefix="/api/portfolio", tags=["portfolio"])
app.include_router(strategies.router, prefix="/api/strategies", tags=["strategies"])
app.include_router(backtests.router, prefix="/api/backtests", tags=["backtests"])
app.include_router(orders.router, prefix="/api/orders", tags=["orders"])
app.include_router(ops.router, prefix="/api/ops", tags=["ops"])


@app.get("/api/health")
async def health():
    return {"status": "ok", "version": "0.1.0"}
