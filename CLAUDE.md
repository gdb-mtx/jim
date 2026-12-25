# Jim (called FIRE inside the code and docs)

A rules-based stock trading system on Alpaca paper accounts, built by George
with Claude Code. This file holds only what the code can't tell you.

**Helping someone through `docs/internship/`?** Read "For Claude" at the end of
`INTERNSHIP.md` first. Where it differs from this file, it wins.

## Where it stands (2026-12-24)

- **One live strategy: account 1 (A1).** The 15 S&P 500 stocks with the
  strongest 9-month momentum, re-ranked every 21 trading days, cut to half
  exposure while SPY is under its 200-day average, then scaled by volatility.
  Accounts 2 and 4 are retired. Account 3 only hosts the VIXY hedge pilot.
- **Paper only.** Real money waits for A1 to at least match SPY over 2-3
  clean cycles, and for the jobs to run somewhere other than a laptop.
- For live numbers don't trust any document: run
  `uv run python3 scripts/live_scorecard.py`, or read
  `data/risk_state/validation_state.json` (A1's validation expires 2027-02-28,
  and trading stops when it does).

**Next, in order:** run the tests on every push; fractional shares (whole-share
rounding left A1 7-14% under-invested at each fall rebalance); A1's crash risk
(`docs/research/A1_REVIEW_NOV2026.md`); stop the VIXY pilot; move the jobs off
the laptop (`DEPLOYMENT_PLAN.md`, waiting on George).

## George's copy of this folder is live

Cron runs from it every 10 minutes and places paper orders, so a half-finished
edit is live too. Build anything that touches `execution/`, `data/`,
`strategies/` or the cron scripts in a git worktree, and merge when the tests
pass. In any other clone, don't install the cron jobs: they are what trades.

## Commands

```bash
uv run pytest -q                                        # all tests, ~2 s: run after every change
./scripts/start.sh                                      # API :8001 + dashboard :5174; ask George to start it
uv run python3 scripts/scheduled_rebalance.py --preflight   # rehearse a trade, send nothing
uv run python3 scripts/filter_check.py --filter spy --dry-run
uv run python3 scripts/run_validation.py --account 1    # the six-test validation
cd dashboard && npx tsc -b --noEmit                     # has old errors; add none
```

Always `uv`, never pip. After editing a `scripts/cron_*.sh` wrapper, copy it to
`~/.fire-cron/`: macOS won't let cron run it from the Desktop.

## Rules, and why

- **Use New York time** through `data/trading_dates.py` (`today_et`), never
  `date.today()`. The laptop travels.
- **Never let a rebalance slip.** The ranking refreshes only on its 21-day grid
  (`REBALANCE_ANCHOR`), so a late trade buys an old list. Live did that for six
  months.
- **Keep the `shift(1)` on the backtest's filters.** A close can only be traded
  the next day. Without it, results look about 5 points a year better by seeing
  the future.
- **Live and backtest must read the same kind of data:** settled daily bars, the
  same volatility scalar, the same grid. When they disagree, check that first.
- **Shared price caches always download from their fixed start date** and hold
  settled days only. A caller that wants less slices its own copy; two outages
  came from callers that rewrote the cache with a short window.
- **One mismatched position blocks the whole account, on purpose.** Alpaca paper
  has reported phantom positions. Fix the mismatch, not the guard.
- **React to a SPY flip the same day.** Waiting for confirmation or for the
  monthly rebalance was tested and gave up most of the benefit.
- **`strategies/portfolio_config.py` imports nothing from `backtesting/` or
  `mode2/`,** so the live path can ship without the research code.
- **Inside `async def` API routes, wrap blocking calls in
  `asyncio.to_thread()`.** One direct Alpaca or pandas call freezes the server.
- **Tickers:** caches use dashes (`BRK-B`), Alpaca uses dots (`BRK.B`). Convert
  with `to_alpaca_equity_symbol()`.
- **The repo is public.** Never commit keys, George's finances or properties,
  the scraped transcripts in
  `data/mode2/transcripts/`, or the book PDFs.

## How we work

- Found a bug? Fix it, add a test that fails on the old code, commit to `main`,
  then explain it in plain words.
- Ask first before placing orders, pushing to this public repo, sending anything
  to anyone, or deleting something that can't be restored.
- When a cause is a pattern, check every place it occurs, not just the one that
  broke.
- Prefer the smaller design and the obvious code path. George comes back to this
  after gaps.
- Judge momentum-style strategies by the gates in `VALIDATION.md` (growth, worst
  drawdown, and their ratio). Judge income or other research by its own goal,
  and understand an idea before comparing it with what exists.
- Agree on the pass mark before running a backtest. A clear "no" gets written up
  like a "yes".

## Where to look

| For | Read |
|---|---|
| What runs when, alerts, runbook | `AUTOMATION.md` |
| Why something is the way it is; past bugs | `HISTORY.md`, newest first |
| Strategy scores and definitions | `STRATEGIES.md` |
| How strategies are judged | `VALIDATION.md` |
| What the book lacks, before proposing a strategy | `BOOK_SHAPE.md` |
| Price data and its incidents | `DATA_SOURCES.md` |
| Frontend and API patterns | `SDD.md` |
| Tested and rejected ideas | `docs/research/`, status at the top of each |
| Overview for an outsider | `CAPABILITIES.md`, `docs/architecture.svg` |

A trade runs through `scripts/filter_check.py` or
`scripts/scheduled_rebalance.py`, then `execution/rebalance_runner.py`,
`rebalance.py` and `alpaca_broker.py`.

## Parked, and what would reopen it

| Idea | Reopen when |
|---|---|
| Hold idle cash in T-bills (SGOV), about +2.5 points a year | real money is funded |
| Correct for S&P 500 survivorship (A1 looks 1-2 points a year too good) | before real money |
| Crypto carry | 30-day funding above 8-10% a year |
| Managed futures (DBMF) | a 2022-style stock and bond crash |
| SPY put ladder, to compare with the VIXY pilot | now: its trigger fired 2026-11-10 |
| Rate-volatility reversal | MOVE index above 120 for a while |
| Crypto momentum (old account 4) | its shadow record has 126+ days and is strong |
| Closed-end fund discounts | any time: the one cheap idea never tested |
| Income "flywheel"; earnings-drift pipeline (`mode2/`) | George picks it up; idle since July 2026 |
