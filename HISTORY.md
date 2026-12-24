# Project history — resolved fixes and decision deltas

Archive of resolved-and-stable changes that used to live in CLAUDE.md as
"(fixed 2026-04-XX)" stamps and "was X pre-Y" parentheticals. Moved here
because every line in CLAUDE.md is loaded into every session — historical
provenance shouldn't pay that token cost forever.

Look here when:
- A code path mentions "post-CN fix" and you want to know what changed.
- A scorecard number differs from an older note and you want the delta.
- You're auditing a metric and need to know whether a known correction
  has been applied.

**C-numbering convention.** Items prefixed `C1`, `C2`, ... `C9`, `C10`,
etc. are this file's stable identifiers for Tier 1 issues — the ones
that changed reported numbers or are open caveats on them. Other docs
(`CLAUDE.md`, `HANDOFF_*.md`, commit messages) reference these labels
without re-explaining; the canonical per-item description lives below.
Numbering is chronological by discovery, not by topic. Gaps are real
(e.g. C8 was never assigned). Tier 2 items use `S` prefix (S1, S2, ...),
Tier 3 use `D`, Tier 4 use `R` — same convention, different sections.

Full per-item history (with all the discovery context, Slack-style status
threads, and follow-up sessions) lives in `docs/archive/AUDIT_MONTH2.md` —
time-capsule, kept for forensic reference. HISTORY.md is the digest.

## April 2026 fix pack — Tier 1 (changed reported numbers)

**C1 — Combined-portfolio calendar / ppy convention** (fixed 2026-04-20).
`run_combined_portfolio` migrated from union calendar + fillna(0) + ppy=365
to equity trading calendar with A4 compounded Fri→Mon + ppy=252. Empirical
delta ≤ 0.3pp CAGR / 0.05 Calmar.

**C2 — BTC MA warmup bias** (fixed 2026-04-20). BTC and SPY MA warmup is
strict (`min_periods=window`) at every live and research site. SMA-125/top2
remains the min-Calmar winner (half A 2.89 / half B 2.94 under strict warmup;
half B was 3.10 under the old min_periods=1 convention).

**C3 — S&P 500 survivorship bias** (NOT fixed). A1 standalone CAGR is ~1-2pp
overstated. Acknowledged caveat; week+ of work to fix; only matters
pre-real-money.

**C4 — Vol-scaling overlay absent from live** (fixed 2026-04-21, option B).
Live vol-scaling wired via `execution/vol_scaling.compute_live_vol_scalar`;
backtest `scalar_cap=1.0` in both live and backtest for sim/live parity.
Effect: A2 dropped PASS → MARGINAL (cap 1.5 → 1.0; the old backtest was
leveraging the low-vol leg up to 1.5× in calm regimes that live could never
realize). A2 CAGR moved 16.9% → 11.0%. A4 remains PASS.

**C5 — Drawdown halt redesigned** (resolved 2026-04-21). Old -15% auto-halt
+ -10% strategy-level breaker were retired: the halt duplicated the
SPY/BTC filters + vol-scaling, systematically exited V-shape recoveries,
and never fired in 16y of IS+OOS data. Replaced with -10% dashboard alert
(banner only, not persisted) + -35% catastrophe halt (only persisted state).
Backtest parity layer: `backtesting/drawdown_halt.py simulate_drawdown_halt`
is a no-op at -35% across all current strategies.

**C6 — Zero fee/slippage in backtest** (fixed 2026-04-21). Per-strategy
transaction costs via `backtesting/costs.apply_transaction_costs`: 5 bps
round-trip equity (slippage only, Alpaca zero-commission), 20 bps round-trip
crypto (bid-ask spread). A4 cost drag came in at ~3.4pp (vs audit's
0.5-1pp estimate) because realized daily turnover on crypto rotation is
~8% / ~20× annualized one-way, not the audit's implied ~2×.

**C7 — `max_position_pct=20%` cap on A4** (fixed 2026-04-21, option C).
Cap removed entirely. Was wired in naming only — three legacy controls
(Fractional Kelly + 2% rule + 20% position cap) all removed.

**C9 — Partial-bar signal contamination (crypto)** (fixed 2026-05-06). Surfaced
during the live↔backtest reconciliation triggered by a -7.3 pp gap on A4 over
14 days of paper trading. The strategy's `generate_signals` was reading
yfinance's "today" bar at fire time — but yfinance daily crypto bars are
dated by UTC-midnight start, and when queried mid-day the latest bar is
*partial* (its "close" is the current scratch price, not a settled day-close,
and it mutates with intraday price action). Because backtest historically
runs against already-closed bars, the live signal was systematically
different from what backtest computed for the same notional date. The same
strategy could rank coins differently at 06:05 UTC vs 23:55 UTC even with no
real change in market structure, just because the partial bar absorbed an
Asian-session move. Fix: drop the partial today-bar in `generate_signals`
before computing momentum, so `pct_change(lookback).iloc[-1]` uses
yesterday's settled close — backtest semantics. Combined with the new 8:05
PM EDT launchd schedule (= 00:05 UTC during EDT, see `AUTOMATION.md`), the
strategy now fires 5 minutes after a UTC bar closes using yesterday's just-
minted settled close as the latest data point. The lesson: "yfinance returns
a row, therefore it's a closed bar" was an unstated assumption never tested.
Should have caught this when the live↔backtest pairs first started
diverging in late April; instead it took a 14-day reconciliation to surface.

**C10 — yfinance settled-bar publishing delay** (resolved 2026-05-06).
Adjacent issue surfaced while diagnosing C9. yfinance does NOT publish a
settled crypto daily bar at exactly UTC midnight — there's a 1-12 hour delay
between bar close and the settled value being available in the API response.
At our 8:05 PM EDT (= 00:05 UTC) fire time, yesterday's settled bar was
typically NOT yet visible, so the strategy was forced to use two-days-ago's
close as "latest" — one extra day of staleness vs. backtest. Resolved
structurally by switching live signal computation off yfinance and onto
Alpaca's `/v1beta3/crypto/us/bars` endpoint (broker-native, produced from
Alpaca's own trade tape; yesterday's bar settles within seconds of UTC
midnight, not hours). New module `data/alpaca_crypto_bars.py`; live call
sites swapped in `execution/rebalance.py`, `strategies/portfolio_config.py`
(`compute_btc_trend_filter`), `scripts/filter_check.py`, and
`api/routes/portfolio.py` (`/api/portfolio/filters`). Backtest historical
data stays on yfinance via `data/crypto.download_crypto_prices` — Alpaca
crypto bars start 2021-01-01 (varies by coin) and don't reach the project's
2018 BTC / 2020 universe historical floor. The C9 drop-today-partial-bar
fix continues to apply because Alpaca's bars are dated by UTC-midnight
start the same way yfinance's are; same data shape, same fix. See
`docs/archive/HANDOFF_ALPACA_BARS.md` for the full migration brief.

**C11 — BNB excluded from live universe** (documented 2026-05-06,
co-resolved with C10). Surfaced during the Alpaca-bars migration: BNB is
not listed by Alpaca in any symbol form (404 across `BNB/USD`, `BNBUSD`,
`BNB`, `BNB/USDT`; absent from the full active-crypto-asset list).
Regulatory non-listing — SEC v. Binance (2023) alleged BNB's 2017 ICO was
an unregistered securities offering and the federal court allowed claims
based on Binance's post-ICO BNB sales to proceed; US-regulated brokers
avoid BNB to limit enforcement exposure. Pre-migration, BNB was in the
9-coin yfinance-fed universe, so the strategy ranked BNB as a candidate
even though Alpaca couldn't trade it — a latent bug where a BNB top-2
signal would have produced a rejected order. Never fired in practice
(`rebalance_log.jsonl` shows BNB never selected as top-2). Migration
naturally fixes this: `data/crypto.LIVE_CRYPTO_UNIVERSE` is the 8-coin
subset Alpaca lists, and `data/alpaca_crypto_bars.get_crypto_bars`
silently drops any symbol Alpaca returns no bars for. Backtest universe
unchanged at 9 coins — minor live↔backtest universe-shape gap on dates
where BNB was top-2 in backtest, accepted as "use what the broker can
trade." Sources: [Alpaca's supported crypto list](https://alpaca.markets/support/what-cryptocurrencies-does-alpaca-currently-support),
[SEC v. Binance press release](https://www.sec.gov/newsroom/press-releases/2023-101).

### A4 live vs backtest divergence analysis (2026-05-17)

Post-mortem on the -$11K gap between A4 live ($87,847) and backtest
($98,869) over Apr 22 → May 16. Three root causes, all resolved:

**1. Late entry (Apr 22-24): ~$2K drag.**
BTC crossed the 125d SMA on Apr 22. Backtest entered at close. Live
account was being set up (first-entry cascading bugs, see below) —
five failed manual attempts before clean fills. First scheduled signal
didn't run until Apr 24 00:05 UTC. The initial BTC+ETH move was missed.

**2. Filter whipsaw (Apr 28-30): ~$2K drag.**
BTC oscillated within 1% of the 125d SMA for three days (Apr 28: -0.15%
below, Apr 29: -0.79%, Apr 30: +0.02% above). Backtest: one clean
cash→invested round-trip. Live: three round-trips — the 4-hourly filter
monitor triggered intraday flips (13:44, 05:44, 16:46, 21:28) each
incurring crypto spread + slippage. Architectural tradeoff: intraday
filter speed is valuable for real regime changes (Sharpe 1.27 daily vs
0.79 monthly) but whipsaws near the SMA threshold.

**3. C9 signal contamination (May 5-8): ~$7-8K drag (dominant).**
Partial-bar bug made live momentum ranks differ from settled-bar ranks.
Live picked BTC+XRP/BTC+LINK while backtest picked ADA+DOT/BNB+BTC.
Three rebalances in 6 hours on May 6 (00:52, 01:17, 06:05 UTC) with
different signals each time. Gap exploded from -$5K to -$16K in four
days. Resolved by C9+C10 fixes (drop partial bar, Alpaca bars for live).

**Structural residual: BNB exclusion (C11).**
Backtest picks from 9 coins, live from 8 (no BNB). BNB selected on
19.2% of OOS days. Impact in the Apr-May window: ~0.56pp ($563). Full
OOS impact is larger (Calmar 6.83 → 5.32 pre-cost/pre-vol-scaling, 9 vs
8 coin). The 8-coin backtest is the honest live-comparable reference.

**Post-fix convergence:** After C9/C10 resolved May 8 and the
liquidation+re-entry reset, live and backtest signals aligned (both
picked ADA+LINK May 9-10). Gap stabilized at ~$11K — the early damage
was permanent because the missed moves and whipsaw losses compounded.

### C12 — Reconciliation race condition (fixed 2026-05-16)

`save_expected_positions` read `broker.get_position_map()` immediately
after order submission — before fills settled. On May 15, DOT buy of
22,162 was still `pending_new`, saved as 10,475 (partial). May 16
reconciliation saw 108% drift → blocked rebalance (invisible on Events
Timeline because the failure returned before `log_rebalance()` was
called). Fix: save `result.target_positions` (intent, not transient
broker state) across all three callers (daily rebalance, filter monitor,
manual API). Reconciliation failures now logged to `rebalance_log.jsonl`
with `execute_error="position_reconciliation_failed"`.

### Combined OOS deltas across the C4+C6 fix wave

- Equity core (A1+A2 at 50/50): **22.3% CAGR / -7.7% MaxDD / Calmar 2.88 → 19.0% / -6.1% / 3.13** (post C4+C6).
- 3-account live book (A1+A2+A4 at 1/3): **30.3% / -7.0% / 4.31 → 26.5% / -6.2% / 4.28**.
- A4 standalone bootstrap CAGR p5/p50/p95: **+25.1% / +45.9% / +74.8%** (20-day blocks) → **+20.9% / +42.9% / +73.6%** (40-day blocks per R9) → **+19.4% / +43.3% / +74.8%** (8-coin live universe, 2026-05-17).

Net: cost-adjusted returns are honestly lower; vol-scaling in both sim and
live cut peak CAGR but improved MaxDD; combined Calmar essentially
unchanged (4.31 → 4.28).

## Tier 2 — Safety / concurrency (all fixed)

- **S1 (2026-04-20)**: cross-process lock race. All three rebalance entry
  points (API `/rebalance/execute`, the launchd-fired
  `scripts/daily_crypto_rebalance.py`, and `filter_check.py`) serialize via
  the same file lock (`dual_rebalance_lock` for the API; `file_rebalance_lock`
  directly in the cron paths).
- **S2 (2026-04-20)**: parquet writes are now atomic via `write_parquet_atomic`
  (write to `.tmp`, `os.replace`).
- **S3 (2026-04-20)**: `save_snapshot` read-modify-write race fixed.
- **S4 (2026-04-20)**: `download_prices` retry loop with coverage gate.
- **S5 (2026-04-21)**: yfinance returning wrong data under right ticker
  → `data/plausibility.py` per-ticker bands + write-time assertions +
  read-time cache-vs-live cross-validation. State surfaced via
  `/api/portfolio/plausibility` + red banner in `FilterStatusBanner.tsx`.

## Tier 3 — Data / correctness (all fixed 2026-04-20)

- **D1**: `backfill_from_alpaca` was using naive local timezone; fixed to ET.
- **D2**: `take_snapshot` / `_patch_today` used `date.today()`; replaced
  with `today_et` helper.
- **D3**: `get_sp500_tickers()` never refreshed; now refreshes per cache TTL.
- **D4**: silent 0% on yfinance SPY failure; now raises.

## Tier 4 — Reporting / audit hygiene (partial)

Fixed:
- **R1** (2026-04-20). Validation Test 2 was labeled `walk_forward_refit`
  but never refit parameters. Renamed to `rolling_oos_fixed_params`; true
  walk-forward REFIT added as Test 6 + standalone explorers
  (`scripts/walk_forward_refit_a1.py`, `_a2.py`).
- **R2** (2026-04-21). `FIRE_VALIDATION_OVERRIDE=1` was global and could
  accidentally unblock retired A3. Retired status is now an unconditional
  block (no override bypasses it); per-account override
  `FIRE_VALIDATION_OVERRIDE_ACCT{N}=1` added; global override still works
  for fail/unvalidated/expired only.
- **R3** (2026-04-21, alongside C5). Strategy-level circuit breaker (-10%
  per strategy) was dead code — never wired into `compute_rebalance`.
  Deleted.
- **R4** (2026-04-21). Journal entries were lost if execute raised mid-
  flight. All three call sites (API, daily crypto cron, filter_check) now
  wrap `execute_rebalance` in try/finally; `log_rebalance` carries
  `execute_error`.
- **R5** (2026-04-21). `reset_circuit_breaker` left no audit trail. Reset
  now writes a journal entry with `source="halt_reset"` and pulls broker
  equity best-effort.
- **R9** (2026-04-21). Crypto bootstrap block size widened from 20d to 40d
  to capture longer regime autocorrelation (BTC bull/bear cycles); equity
  stays on 20d. A4 p5 CAGR tightened +25.1% → +20.9% — more conservative,
  still passes p5≥0.
- **R11** (2026-04-21). `check_price_staleness` silently skipped symbols
  with unfetchable new prices. Now flagged as `drifted` with
  `reason="unfetchable"`; API renders "(unfetchable)" in the 409 detail.
- **R12** (2026-04-21, alongside C7). Kelly / fractional-Kelly position
  sizing in `RiskManager` was dead code — never called from any rebalance
  path. Deleted (`calculate_position_size`, `PositionSize`,
  `kelly_fraction`, `max_loss_per_trade_pct`, `max_position_pct`).
  `kelly_criterion` remains as an informational reporting metric in
  `backtesting/metrics.py` only.
- **R16** (2026-04-21). Rebalance journal didn't persist `vol_scalar` /
  `vol_scalar_diagnostics`. Now does, across all three callers.

Still open (none block paper or real-money operation):
- **R6** — `marginal_portfolio_contribution` correlation uses native
  overlap; CAGR uses union+fillna. Different samples for the two halves
  of the portfolio-fit metric.
- **R7** — Sterling ratio groups by `.index.year`, so partial start-year
  inflates the mean.
- **R8** — OOS/IS CAGR ratio gate threshold (70%) is gameable by moving
  `TRAIN_END`; not load-bearing today since all strategies clear by a
  wide margin.
- **R10** — CLOSED 2026-12-24. `is_non_tradeable` matched ticker spellings;
  it was logged as a future small-cap risk but already hid four S&P 500
  names and blocked a live trade (entry below).
- **R13** — Live rejects negative weights as a defensive guard, but no
  current strategy generates negatives. Belt-and-suspenders, kept as-is.
- **R14** — Backtest uses yfinance adjusted closes; live uses Alpaca
  `get_latest_prices()`. Indirectly counted under C6 (transaction costs);
  vendor discrepancy itself is a latent gotcha around splits.
- **R15** — Live qty rounding (`int(dollar/price)` for stocks, 8-decimal
  for crypto) silently drops sub-1-share positions; backtest assumes
  fractional. Cumulative impact <0.1% CAGR.

## 2026-12-24 — The trade is rehearsed every day

Six times in 2026 the path from signal to order failed and live trading was
how we found out. The pre-flight already checked that path, but only on the
two sessions before a scheduled rebalance, and a SPY flip can come on any day.

- The pre-flight now runs every day, and its trade step is the live code:
  `rebalance_account(dry_run=True)` takes every step except the lock and the
  orders. Before this, `--dry-run` returned at once and checked nothing.
- A block is announced once it has failed twice in a row, with its reason,
  and again when it clears. Rules in `scheduler_state.next_notice`, table in
  AUTOMATION.md.
- Found on the way: a network failure during a rebalance was reported as
  "locked by another process", because requests' errors are OSErrors.

It would have flagged WST on 12-18. A2's 26-day block was the same kind of
failure, but only A1, the one live account, is rehearsed; a second live
account needs adding here. It would not have caught the stale rankings (03-09
to 09-09) or a closed lid.
Tests: `tests/test_dress_rehearsal.py`, `tests/test_scheduler_state.py`.

## 2026-12-24 — SPY flip to full exposure never traded (WST read as a warrant)

SPY closed above its 200-day average on 12-23 ($734.44 vs $732.49). The
16:00 PT filter check saw the flip, tried to rebalance A1, and was blocked:
"WST: missing — broker=0, expected=8". A1 held the 8 shares all along.

Two bugs, one on top of the other:

1. **The broker client hid WST from itself.** A rule from April meant for
   warrants (`WS[A-Z]$`) dropped any ticker ending in WS plus a letter from
   the position map. In today's universe that is WST, WSM, NWS and NWSA. WST
   was first bought in the 12-18 rebalance, and the drift check warned every
   4 hours from then on (31 times). Fix: a position is non-tradeable only
   when Alpaca gives no price for it, which is what the one real case (the
   HOLX CVR) looks like. The spelling rule is gone.
2. **A blocked flip was saved as done.** `filter_check.py` wrote the new
   scalar whatever the rebalance returned, so every later run read "No filter
   changes detected". Fix: the scalar is saved only after `executed` or
   `no_trades`; otherwise the flip stays pending, the next 4h run retries,
   and the notification says NOT TRADED with the reason.

Without the fix the 2027-01-21 rebalance would have been blocked too. Cost:
one half-day session at half exposure, roughly $100 on a $96K paper book.
Same class as the 09-09 entry (A2 blocked 26 days): the guard did its job
both times, and both times the only alarm was a macOS "Drift" banner that
never said the next trade would be blocked.
Tests: `tests/test_filter_check_flip.py`, `tests/test_alpaca_broker_guard.py`.

## 2026-12-11 — Yahoo removed from the project; stale-content refreshes rate-limited

The last Yahoo cache (the research ETF panel) lacked Friday's settled bar
all evening, so every dashboard request found it content-stale and
re-downloaded it — 25 ETF-panel and 42 VIX downloads per page load, ~1
CPU-minute per server start (40-80% of a core for ~3 minutes). ETF panel
→ Alpaca SIP + `data/banked/etf_pre2016.parquet` (frozen pre-2016 slice
of the last Yahoo cache). A refresh that comes back still stale is reused
for 5 minutes (`STALE_RETRY_MINUTES`); ETF and VIX refreshes are
single-flight. Shares outstanding → SEC EDGAR; PEAD earnings → Finnhub +
SEC 8-K; research price loads → Alpaca; BNB dropped (C11: backtest
universe = live = 8 coins). ETF strategies' CAGR within 0.1pp (2010+),
identical OOS; a double page load now costs 1 download and 5.3 s CPU.
Detail: DATA_SOURCES.md 2026-12-11.

## 2026-11-30 — Backtest financing charged only on actual borrowing; A1 revalidated

`apply_vol_scaling` charged 5.5%/yr on (scalar − 1), which assumes a
fully invested book. A1 holds 20–50% of equity in stocks (weights
median 0.42 since 2023, max 0.62), so even at the 1.5× cap it almost
never borrows. The overlay now takes the book's invested fraction
(`gross`, from the strategies' weight sums, scaled by the filters) and
charges (gross × scalar − 1)+.

- **A1 revalidated: PASS**, OOS CAGR 29.8%, MaxDD −17.1%, Calmar 1.74,
  bootstrap p5 +13.6%. The same data on the old model reads 27.1% / 1.56.
  10-20's 31.6% / 1.92 predates the Oct–Nov drawdown.
- The validation expiry moved to 2027-02-28.
- The live vol scalar is unchanged: financing never fed it.
- Fully invested books are unchanged too (`gross=None` keeps the old charge).

Open item: Test 2 (rolling OOS) and Test 6 (refit) still run the
adapter's own `strategy_fn`. It applies the SPY filter on the day it
flips (the one-day look-ahead `run_portfolio` dropped on 09-25) and has no
vol overlay. The headline gates (Tests 1 and 4) use `run_portfolio` and
are correct.

## 2026-11-30 — A1 measured-window review: parity passed, gate not met

The first three automated cycles (09-21 → 11-30) are done. A1 −11.6% vs
SPY −5.3%; the backtest of the same strategy −12.5%. Execution parity
passes: live is within ~1.5pp of its backtest and every gap has a cause.

- Late SPY flip with the laptop closed: −0.6pp.
- SNDK split never applied by Alpaca paper: −0.6pp (accounting).
- Vol scalar held per cycle: −0.2pp.
- Whole-share under-investment: +1.1pp, a gain only because the market fell.

The gate (alpha ≥ 0) is not met: the strategy hit a momentum crash in
AI-hardware names, a 6th-percentile window vs SPY since 2011. A1 stays on
paper and is not retired.

Also found: the backtest's margin interest is phantom for A1, which is
20–50% invested. Out-of-sample CAGR is 29.8%, not 27.1%, once only actual
borrowing is charged. The VIXY pilot lost $801 over two late round trips.
Full numbers, lessons and ordered next steps:
`docs/research/A1_REVIEW_NOV2026.md`.

## 2026-11-04 — Review fix pack: tail-leg sizing, midday bars, scorecard window, pre-flight currency

Five bugs from the 11-04 state review. None touches A1's trading path
(measurement window 09-21→11-18).

- **Tail-leg pilot sized on retired A2's cash.** `_book_equity()` still
  summed A1+A2. A2 has held ~$94K of cash since its 09-25 liquidation, so
  a trigger would have bought ~$9.6K of VIXY (9.8% of the live book)
  instead of 5%, with the 6% cap scaling along. It now sums
  `active_accounts()` ($4.9K on 11-04). It never fired; ratio 1.03 vs 1.10.
- **Macro composite voted on midday bars.** `get_equity_closes` returned
  today's forming bar, and only the cache writers dropped it. On 11-04
  the 12:00 ET fire read defense (XLU/SPY 0.13% above its SMA) as calm,
  alerting "4→3 easing" and then "3→4 building" at 16:00. The primitive
  now drops unsettled rows for every caller. That is the class fix: the
  scorecard's SPY pull had the same exposure intraday.
- **Scorecard scored mismatched windows on weekday evenings.** The day's
  snapshot lands at the ~20:00 filter fire, so an earlier run compared
  live through yesterday with signal/SPY through today. A manual 11-04
  run read cycle-2 drag +1.92%; the true figure is +0.25%. Cycles now end
  at the last date all three series hold, printed in the header.
- **Pre-flight verdicts outlived their window.** 10-20's manual
  `--preflight` for 11-18 showed on Ops as "all checks OK (15d ago)". It
  had also used up the first-verdict notification, so the scheduler's OK
  on 11-14 would have been silent. A FAIL for an already-traded rebalance
  would have kept Ops amber for a month. Manual runs are now stored
  `manual` and never silence the scheduler. `preflight_is_current` (taken
  inside the target's window, not yet traded) gates both the colour and
  the amber health; otherwise Ops says when the window opens. The window
  has one definition (`preflight_window_start`, Saturday for a Wednesday
  rebalance). `last_rebalance_after` moved to `execution/rebalance_log.py`
  so the scheduler and Ops share it.
- **Cosmetic.** After the close, data-freshness skipped the last row of
  equity caches (crypto-era forming-bar logic, but equity caches are
  settled-only), so S&P read 11-03 while holding 11-04. The Ops "next run"
  for the rebalance said 15:10 ET; the first fire that can trade is 14:50.

## 2026-10-21 — A1 overlay research: sign-aware scaling rejected, idle cash priced

`scripts/a1_overlay_research.py` (no look-ahead; reproduces the production
scalar bit-for-bit, then re-applies it under gates). Every sign-aware gate
— cap 1.0 below the SPY 200d, in own drawdowns of 3/5/8%, on a negative
own 63d return, combined — costs 2.5–4pp OOS CAGR for 1–2.5pp less
drawdown with Calmar flat (1.86–1.98 vs 1.92); A1's own de-risk stack
already covers the regime, and at the cap the account is only ~46%
invested. Item two of the A1 program closed. Idle cash at the 3-month
T-bill (FRED DTB3): +2.5pp OOS CAGR, Calmar 1.92 → 2.12; ~0 in 2010–2015.
Backtest stays yield-free (paper earns nothing); SGOV sweep goes on the
real-money checklist. `docs/research/A1_OVERLAY_OCT2026.md`.

## 2026-10-20 (evening) — Post-close staleness bug: today's settled row read as a forming bar

Found by the first manual pre-flight after the close hanging 5+ minutes:
`content_is_stale` kept the crypto-era rule "a row dated today must be a
partial bar — step back one", so an equity cache correctly holding
today's settled close compared *yesterday* against the required
last-completed session and refreshed — every post-close caller
re-downloaded the whole S&P panel (pre-flight, preview, my own query).
Equity caches have held settled rows only since 09-25, so the rule now
compares the last row directly (crypto branch unchanged). Same session:
the scheduler warms SPY/VIX/S&P at its first fire after the close
(closing the 16:05→20:00 gap that would have raised a false pre-flight
ATTENTION on every rebalance eve), and pre-flight tolerates a one-session
VIX lag (CBOE publishes hours after Alpaca settles). Pattern worth
naming: each of today's three bugs was a *correct* rule from one era
meeting a *correct* rule from the next — the tests now pin the
interaction, not the rule.

## 2026-10-20 — Scheduler heartbeat + pre-flight: decisions made visible

The 09-21 (closed lid) and 10-20 (cache missing the grid bar) failures
both looked like health on the Ops panel, which only knew about trades.
`execution/scheduler_state.py`: every scheduler fire writes a heartbeat
(decision + reason, crash included; stale > 30 min = red), and on the two
sessions before a rebalance the scheduler pre-flights the chain —
validation gate, caches hold the last completed session, ranking pipeline
runs and is dated on the grid bar once settled, broker reachable, crontab
entry — re-checking every ~3h and when the grid bar lands, notifying once
per verdict change. Ops row shows both; `--preflight` runs it by hand.

## 2026-10-20 — yfinance retired from every live and validation path (Alpaca SIP + CBOE)

Same day as the scheduler incident below, George called the class: no
more Yahoo caches on anything that trades or validates. Probe: Alpaca's
free tier serves consolidated (`feed=sip`), split/dividend-adjusted daily
bars back to 2016-01-04. Pre-cutover test on the full 499-name panel —
median close difference 0.002%, A1's top-15 identical on 44/46 grid
dates (Jaccard 0.995), OOS 31.6%/1.92 vs 30.7%/1.87 — then the rebuild:

- `data/alpaca_equity_bars.py`: per-symbol throttled loader (200 req/min →
  ~4.5 min for the S&P panel, deterministic, vs 5-45 min + DNS timeouts)
  and `splice_banked`, which prepends the one-time banked yfinance segment
  (`data/banked/`, `scripts/bank_pre2016.py`, gitignored — back it up)
  rescaled by the median fresh/banked ratio over a Jan-Mar 2016 overlap.
  Adjusted closes re-base on every dividend, so the Alpaca range is
  re-pulled whole each refresh. A symbol whose overlap ratio is not
  constant (MAD/median > 1%) is a different instrument behind a reused or
  reorganised ticker — APTV, BKR, JCI, VTRS, AMCR, LIN, SW — and gets no
  banked history rather than a fake seam return (the std-based first cut
  tripped on a single bad print; MAD doesn't). SKYD drops out of the panel:
  Alpaca's history starts at the 2025 listing and the existing 80%-of-500-
  sessions gate applies; yfinance had spliced the predecessor's history.
- `data/cboe.py`: VIX/VIX9D/VIX3M from CBOE's own CSVs (1990→, no key);
  matches the yfinance VIX cache except two bad Yahoo prints.
- `data/sp500.py`: `download_sp500_prices` and `download_vix` rewired;
  new `download_spy` replaces `download_and_cache(["SPY"], cache_name=
  "spy_filter")` at all seven call sites, so a TTL expiry can never
  re-download SPY from yfinance over the Alpaca cache. Macro composite
  inputs, the tail-signal VIX ratio and the scorecard benchmarks moved
  too. Crypto: BNB frozen at banked history, bootstrap path removed. The
  ETF universe (`download_and_cache`) stays on yfinance for research only,
  loaded lazily by `run_portfolio` and excluded from the dashboard red dot.

Revalidated A1 on the new source: **PASS 31.6% / −16.5% / Calmar 1.92**,
ratio 193%, p5 +12.6% (09-25 on yfinance: 32.1% / 2.02 — the delta is
source + three weeks of a drawdown). The first fully unattended
rebalance fired the same afternoon on the calendar-based scheduler: 16
orders, 16 filled, ranking dated on the grid bar.

## 2026-10-20 — Scheduler couldn't see its own rebalance day (cache missing the grid bar)

At 12:43 ET on rebalance day the Ops panel said "next run in 29d" and a
dry-run said "not due — last grid 09-18 is 32d ago". Chain: the
scheduler's due-check read the S&P cache through `download_sp500_prices()`;
its 24h TTL expired at ~15:31 every day, so the 10-minute cron was always
the first caller after expiry and re-downloaded *pre-close*; the 09-25
unsettled-row guard then (correctly) dropped that day's bar; the TTL
protected the gap for 24h; repeat. The cache was permanently one session
short, so 10-19 — the grid bar for 10-20 — was never there. The 10-06 log
shows the same path stuck 60 minutes in yfinance DNS timeouts, every 10
minutes. Fix: (1) due-check is pure calendar (`live_rebalance_dates` +
`previous_session`), no cache read; (2) equity `content_is_stale` now
requires the last *completed* NYSE session (was "within 4 calendar days"),
so the post-close filter-cron fire refreshes and the TTL settles after the
close; (3) the filter cron warms the S&P cache only post-close; (4) the
scheduler reads the cache file directly, refreshes once inside the window
if the grid bar is missing, and the runner refuses to execute unless
`signal_asof` equals the grid bar (`require_signal_asof`) — a stale cache
can never put a month-old book on; (5) Ops "next run" shows today on a
rebalance day before the window. Cache force-refreshed at 12:46 ET; the
14:50 ET fire traded the 10-19 ranking.

## 2026-09-25 — Gremlin pass on A1: filter look-ahead, partial equity bars, intraday snapshots

Asked whether more gremlins hid behind the 09-09 grid bug. Three found,
all fixed the same day:

1. **Backtest SPY/BTC filter look-ahead (material).** `run_portfolio`
   scaled day D's return by the filter state computed from D's own close.
   Lagging it one day (`shift(1)`) moves A1 OOS 2023→ from 36.8% /
   Calmar 2.83 to **32.1% / −15.9% / Calmar 2.02** — 15 flips, but flip
   days are big-move days by construction, so one day of look-ahead is
   worth 4.7pp. Live's 4-hourly monitor acts from ~15:00 ET on D with a
   live price, so reality sits between the two; the backtest now takes
   the conservative side. Revalidated: PASS on every gate (ratio 199%,
   bootstrap p5 +12.4%). SPY over the same window: Calmar 1.19. All
   earlier A1/A2/A4 headline numbers carried this bias.
2. **Equity caches could hold a forming bar as a close.** yfinance serves
   the current session's partial bar as today's daily row; a cache
   written mid-session carried a 3 PM price as the "close" for up to 24h
   (the C9 class, equities edition). `drop_unsettled_equity_rows` on
   every equity cache write: today's row is dropped before 16:05 ET.
3. **Equity snapshots were intraday samples.** `take_snapshot` ran on
   every 4-hourly SPY fire and the first fire of the day won, so a row
   dated D held whatever equity the 03:00/11:00/15:00 ET fire saw (09-21:
   105,797 vs the 106,431 close) — ±0.5% of noise in every live-vs-signal
   and live-vs-SPY figure, plus weekend rows. Alpaca's daily portfolio
   history is now the source of truth: `backfill_from_alpaca` overwrites,
   `take_snapshot` only fires after the close, weekend rows dropped;
   A1/A2 history rebuilt from Alpaca (1A).

Also: retired accounts lose their dashboard tab and chart series; the
correlation panel hides with a single live account.

## 2026-09-25 — A2 retired; the book is A1; live-tracking clock reset to 2026-09-21

**A2 retired.** Pre-committed trigger (Q4: live Calmar < 1.0 → kill or
DBMF swap) executed six days early on structural evidence: OOS Calmar
0.90 under the 1.0 gate at the anchored phase (09-09); bug-free synthetic
−6.3% vs SPY +15.6% since 2026-03-09 with live at −6.2% — live tracked the
strategy, so the harness fixes left no excuse; −6% over the last three
months at the 1.5× vol-scaling cap while SPY +3% (vol scaling is sign-
agnostic: a calm losing book gets *more* leverage). 33 market sells
queued 09-25 after the close (fills 09-28 open); the non-tradeable
`436CVR021` CVR stays. Propagated the A4 way: ACCOUNT_INFO status
`retired`, gate state `retired` + reason, filter map, scheduled rebalance
(via `active_accounts()`), Ops job name, dashboard metadata/tab,
expected-positions cleared, journal `source="retirement"`. Scorecard:
`ACCOUNTS = {1}`, synthetic 70/30 book removed, shadow tracking
generalized to every retired strategy (A4 vs BTC, A2 vs SPY). DBMF swap
stays parked under the 2022-class-event trigger.

**Live-tracking clock.** `data/trading_dates.LIVE_CLOCK_START =
"2026-09-21"`: the dashboard equity chart, SPY benchmark, performance
table and scorecard cycles start there — the first automated cycle
boundary on the anchor grid; the clean 09-22 rebalance sits inside its
first day. Everything earlier was traded on stale rankings (03-09→09-09
live +5.6% vs bug-free +22.8%, HISTORY.md 2026-09-09/10) and is history,
not evidence. Snapshot files are untouched; `/api/portfolio/history?full=1`
returns the full series. The Combined performance row now sums active
accounts only (a retired account's post-clock rows were leaking in).

## 2026-09-21 — First automated rebalance day lost to a closed lid (fires now every 10 min)

The scheduled rebalance fired at 14:10 ET ("110 min to close — waiting")
and then never at 15:10 ET: `pmset` shows clamshell sleep 11:59:40→12:12:15
PT, straddling the one fire minute that could trade. Cron never catches
up a missed minute (laptop-scheduling silent failure #6). The 7-day
catch-up traded the 09-18 ranking on 09-22 instead. Fix: cron fires every
10 minutes, so the 75-minute window holds six chances; `--if-due` logs
only when due. Durable fix remains Fly.io (DEPLOYMENT_PLAN.md).

## 2026-09-10 — A4 fresh look after the grid bug: stays retired

Asked whether the 09-09 stale-ranking bug exonerates A4. It doesn't — A4
re-ranked daily (`holding_period_days=1`), so grid phase never applied.
The pre-committed +10% shadow reopen trigger had fired (+16.6% since
07-13, BTC +25.8%, in-market 34%), so the retirement kill test was re-run
on data through 09-09 (state snapshot restored to `retired` afterwards;
report `data/validation_reports/account_4_20260910_103659.md`). Aggregate
OOS still "PASS" (36.1%, carried by 2023's +58%), but the walk-forward
decay continued into a new sixth window: 58.2 → 34.4 → 22.3 → 23.5 →
9.1 → **3.8% CAGR, −14.9% MaxDD, Calmar 0.26** (2025-06→2026-06). The
shadow's two months are the rally slice after that window ends. Verdict:
retired stays retired; the scorecard's reopen trigger now requires ≥126
post-retirement days before saying "diverging". Filed, not actioned: the
refit grid prefers an EMA-150 BTC filter over SMA-125 (Δ Calmar +1.16
across windows) — a kill-test candidate if crypto momentum is ever
re-scoped, with the usual caveat that every decaying strategy's refit
says a different filter would have helped.

## 2026-09-09 — 21-day A1/A2 rebalance automated (cron, hourly `--if-due`)

The manual "Preview → Execute at 3 PM ET" was the last calendar action and
the weakest link: August slipped 8 days, A2 missed a cycle entirely, and
with the grid fix below a late rebalance trades a stale ranking by
construction. `scripts/scheduled_rebalance.py` fires hourly and trades
when the latest settled S&P bar is a grid date (or within a 7-day
catch-up), nothing is journaled since, and the market closes within 75
min — through `execution/rebalance_runner.rebalance_account`, extracted
from filter_check.py so the filter monitor and the scheduler share one
guarded path. Calendar helpers (`REBALANCE_ANCHOR`, NYSE holidays,
`live_rebalance_dates`) moved to `data/trading_dates.py`; the Ops panel
lists the job (next run from the calendar, last run from the journal tag
`scheduled_rebalance`). Runbook in AUTOMATION.md.

## 2026-09-09 — Live traded stale rankings: re-ranking grid phased to the live calendar

Decomposing A1's 07-22→08-20 cycle (live −0.99% vs signal +1.88%): live
and the signal held the same 15 names (13/15 overlap; +0.23% execution
residual in live's favour), but the signal re-ranked on 08-07 while live
kept the July semis book until 08-28 — **−2.33pp of the −2.88pp was
rebalance timing**. Root cause: every strategy's grid was
`valid_idx[::holding_period_days]`, i.e. every 21 bars counted from the
first bar of whatever frame it was handed. Live rebalances on the
04-21-anchored calendar and reads `signals.iloc[-1]` — the ranking
forward-filled from the last grid date — so live always traded a
2-3-week-old ranking (08-28 bought the 08-07 book). Worse, the phase
depended on the frame start: live sliced ETF prices to 2023+ while the
backtest started 2010, and a truncated cache (below) silently moved the
grid.

Fix: `strategies/base.py` `REBALANCE_ANCHOR = "2026-04-21"` +
`rebalance_dates()`; every strategy's grid (10 call sites, 7 files) is
now every 21 bars phased so the bar *before* each live rebalance date is
a grid date (live trades on D with data through D-1, so row D-1 must be
the fresh ranking). The backtest's phase IS the live phase; A1 and A2's
components share one grid. `signal_asof` / `signal_age_days` now ride
through preview, the journal and the panel — a rebalance that slips past
its grid date shows its book as stale instead of hiding it. The live
scorecard's `CLEAN_START` reads the same constant. OOS numbers re-run at
the anchored phase (see the 2026-09-09 validation entries in
STRATEGIES.md / CLAUDE.md).

Same session, second cache-truncation incident: `download_sp500_prices`
had no canonical floor, and the 4-hourly macro composite calls it with
`start="2024-01-01"`. On 09-08 16:01 it was first to a TTL-expired cache
and rewrote it as 673 rows from 2024 — validation, scorecard and every
backtest then ran on 2.7 years of data (my first re-validation came back
FAIL for "insufficient history"). `SP500_CACHE_FLOOR = "2010-01-01"`:
writes download from the floor, cache hits refuse a frame starting after
it, end-bounded / max_tickers requests never write. The ETF cache-hit
path got the same depth check. Class now closed for all shared caches.

## 2026-09-09 — Reconciliation guard blinded by a corporate action (A2 blocked 26 days)

EA was taken private; Alpaca ledgered a cash merger on 2026-08-14 (50 sh
→ $10,500 at $210). `execution/position_reconciliation.py` — built for
Alpaca's phantom-position bug — saw "EA missing vs expected 50" and
`compute_rebalance` returned zero targets and zero orders, which the
dashboard rendered as the green "Portfolio already at target — no trades
needed." Every A2 preview from 08-14 on, including the 08-20 cycle-1
rebalance, was silently blocked; the only signal was the 4-hourly "Jim
Drift (acct 2)" macOS notification. Execute was correctly guarded (409),
but unreachable — the UI hides the button when the order list is empty.

Fix: (1) the guard consults the broker ledger on mismatch —
`AlpacaBroker.get_corporate_actions()` (MA/REORG/SC/SPLIT/SPIN/JNLS
since the saved state's timestamp) — and a mismatch explained by a
ledgered event passes with the event cited; phantom shorts never pass.
State re-baselines at the next successful execute. (2) Preview now
returns `position_mismatch` + details and the panel shows a red
"Rebalance blocked" block instead of the green lie. (3) Same broker
lookup wired into the 4-hourly drift check.

Same session: editing `execution/alpaca_broker.py` wedged the dev server
— uvicorn `--reload` waits forever on an in-flight request whose worker
thread is stuck (the 08-11 "server reload wedged" line was this class).
`scripts/start.sh` now passes `--timeout-graceful-shutdown 10`.

## 2026-08-13 — Crypto cache refresh migrated yfinance → Alpaca (C10 class closed for backtest caches)

The two backtest-only crypto caches (`btc_prices`, `crypto_prices`) were
the last refresh paths drinking from yfinance's settled-bar publishing
delay (C10 class): every evening after 00:00 UTC, yfinance serves
"two-days-ago + today's partial" with yesterday missing, so the dashboard
freshness pill flagged content-stale for up to 12h nightly and the
refresh button couldn't fix it (re-downloading fetches the same gap).
Verified 08-13: yfinance missing the settled bar Alpaca had served for
hours.

Fix (`data/crypto.py`): on refresh, every bar inside a coin's Alpaca
listing range is (re)written from Alpaca via `combine_first`; banked
yfinance history fills earlier dates (Alpaca floors are ragged — BTC/ETH/
SOL/LINK 2021-01, AVAX 2021-11, DOT 2023-08, XRP 2024-01, ADA relisted
2026-02). Caches now hold settled bars only (`_drop_unsettled`) — no more
partial-bar rows (C9 class) in the files at all. BNB (Alpaca non-listing,
C11) appends best-effort from yfinance in a 14-day self-healing window and
never blocks a refresh. yfinance remains load-bearing only on the
bootstrap path (cache missing/corrupt → pre-Alpaca history re-download).
End-bounded research calls now slice the shared cache instead of hitting
yfinance separately. Price seam at each coin's Alpaca floor is ~0.01-0.1%
(venue aggregation difference) — noise for momentum ranks; historical
values inside Alpaca ranges shifted once at migration and are stable
thereafter.

Executed `docs/archive/PUBLIC_PLAN.md` (execution deltas recorded in that
file). History rewritten twice while private (git-filter-repo): Insider
Monkey transcripts, the References proposal's personal Drive links, and
`docs/archive/BRIDGE_STRATEGY_REVIEW.md` (personal financials) stripped
from all history; all SHAs changed. Because force-push does not purge
GitHub's serverside objects (old SHAs verified still fetchable), the repo
was recreated fresh — and renamed: **public name Jim** (FIRE never
delivered its namesake; Jim Simons' system worked). Old repo survives
privately as `gdb-mtx/fire-archive` (pre-scrub history — never publish).
Display strings renamed FIRE→Jim (dashboard, API title, account labels
"Jim 0.x", notification titles); `FIRE_*` env vars, paths, and internal
docs unchanged. PolyForm Noncommercial license; README rewritten for
strangers. Travel watcher disabled in both repos (no daily-cadence
client; `NTFY_TOPIC` not carried to jim). gitleaks clean over full
history; the SEC-required EDGAR contact email kept deliberately.

## 2026-08-12 — Sizing made honest: signal-book scalar, financing drag, vol_target 0.18

Three-part pack (commits 9a10990, 0ac2406), then revalidation:

1. **Signal-book vol scalar (exact backtest parity).** The live scalar now
   comes from the signal book via `run_portfolio`'s stages-out capture —
   bit-for-bit what `apply_vol_scaling` computes. The old account-equity
   estimator had three structural divergences (compositional lag, leverage
   feedback, weekend-row dilution) and applied 1.084 where 0.833 was
   correct on 2026-08-12. Kept as a diagnostic only.
2. **Margin financing modeled.** `apply_vol_scaling` gains
   `borrow_rate_annual` (default 5.5%): gross above 1.0× pays daily
   financing in every backtest and validation path. Every pre-August
   levered number booked the margin for free.
3. **vol_target 0.15 → 0.18** on both equity books per the 08-12 juice
   grid (OOS 2023+, net of costs + financing); cap raise past 1.5
   rejected in every combo.

Revalidation on the honest model: **A1 PASS — CAGR 33.0%, MaxDD -13.2%,
Calmar 2.49, ratio 174%, bootstrap p5 +14.4%.** **A2 MARGINAL — CAGR
12.9%, Calmar 1.05, ratio 84%** (target is a no-op for A2 — raw vol ~7%
pins it at the cap; the entire 16.8%→12.9% drop is the financing drag).
MARGINAL allowed for paper; Q4 Calmar < 1.0 kill/swap trigger stands.
The 50/50 combined figure (24.1%) is superseded — book goes ~70/30 at the
08-20 rebalance. Also: daily position-drift check added to the SPY cron
leg (broker vs last-rebalance targets, notifies same-day). Platform
hardening 08-08..11 (three cache incidents → 54-call-site hot-path audit,
canonical floor starts, cron-warmed caches) is chronicled in
`DATA_SOURCES.md`; the daily-rebalance staleness watchdog was removed
with its job.

## 2026-07-18 (later) — A1 book-level vol scaling added (George-approved)

Investigation trigger: A1's clean-window lag vs SPY (dashboard impression
confirmed: +1.34% vs +4.78%, 04-22→07-17). Diagnosis chain: execution
parity CLEAN (live +1.34% vs signal-path +1.46% — no A4-style drag);
controls ruled out sizing scheme (RSP +5.8%) and factor (MTUM +9.6%);
root cause is **design** — StockMomentum vol-targets each name at 20%
((0.20/vol_i)/15) and never re-levers the diversified aggregate, so the
book ran 22% gross (6th percentile since 2019; 16-year average 40-70%)
with the 2026 all-AI-semi momentum cohort at 60%+ name vol. The
diversification benefit was computed and discarded.

Fix: the same book-level vol-scaling overlay as trend_lowvol
(0.15 target / halflife 21 / floor 0.5 / cap 1.5) on `sm_filtered`,
riding the config-driven cap infrastructure from the morning's A2 work.
Backtest: OOS CAGR 25.3% → **31.2%**, MaxDD -9.9% → -11.0%, Calmar 2.56
→ **2.84**. Full 6-test validation PASS (Test 2 median CAGR 18.8% over
26 windows; bootstrap p5 **+15.3%** — above the CAGR gate itself;
Test 6 PASS). Alpaca margin confirmed on A1 (multiplier 4, Reg-T BP
$191K; 1.5× gross $157K fits 2× overnight; all names marginable).
Live scalar at deploy ≈ 1.08 (realized vol 13.9% vs 15% target) —
extensions grow when the momentum cohort rotates calmer. Live from the
2026-07-22 rebalance.

## 2026-07-18 — A2 cap=1.5 restored; validation MARGINAL → PASS

The vol-scaling cap on A2 (`trend_lowvol`) returned to its original
validated design: `scalar_cap` 1.0 → 1.5 in `portfolio_config.py`
(single source — backtest, validation, and live all read it). The 2026-04
cap=1.0 "alignment" existed because `execution/rebalance.py` hardcoded
the cap on the claim "Alpaca paper is spot-only" — true only for crypto.
A2's equity paper account has Reg-T margin (multiplier 4 reported,
2× overnight is what matters; 1.5× gross needs $151K on $100K equity —
fits). Live path now takes the cap from config, clamps crypto books to
1.0 unconditionally, allows weight sums up to the configured cap (loud
failure above), and refuses levered targets on non-margin accounts with
a buying-power log line.

Validation (full 6-test, 2026-07-18): **PASS — OOS CAGR 16.8%
(was 11.0%), MaxDD -10.8%, Calmar 1.56, OOS/IS ratio 99%, bootstrap p5
+11.5%.** Matches the April sweep's shelved projection (16.6%/1.54).
~+2pp book CAGR at A2's ⅓ weight. First levered rebalance: 2026-07-22
(A2's live realized vol ~7-12% vs 15% target → scalar pins at cap).

Caveat logged for real money: backtest models no margin interest. At
~8% broker rates, fully-extended 0.5× borrow costs ~4% of equity/yr;
vol-scaling is only extended in calm regimes, so realistic net drag is
~1-2pp of the +5.8pp gross lift. Paper pays no interest — revisit at
the Fly/real-money gate.

Same session: VIX9D/VIX3M tail signal added to the 4h SPY filter cron
(`scripts/filter_check.py`, alert-only via macOS notification + state
fields `vix_ratio`/`vix_backwardation`, threshold 1.10, never triggers
a rebalance). Tail-leg context: `docs/research/EVENT_KILLTESTS_JUL2026.md`.

## 2026-07-13 — A4 retired (Crypto Momentum Rotation)

Marked `status="retired"` in `validation_state.json` (unconditional
rebalance block, same mechanism as A3). Account was 100% cash since
2026-06-01 (BTC below 125d SMA), so retirement executed zero trades.
Cron entries left in place — the gate returns `skipped` once per UTC
day, which marks the day done and keeps Ops staleness quiet.

Three independent legs, any one of which would have blocked promotion;
together they close the account:

1. **Edge decay.** Test-2 walk-forward CAGR decays monotonically across
   windows: +59.1% (2022-12→2023-12) → +35.2% → +23.3% → +24.6% →
   **+9.6%, Calmar 0.87** (2024-12→2025-12) — the newest window is below
   the Calmar 1.0 funding gate. The strategy monetized the 2020-2023
   alt-trend regime; 2024-2025 crypto is BTC-dominated chop.
2. **Execution never live-validated.** Live -23.1% vs signal-only -5.2%
   (+17.9pp drag). Rebalance-log forensics (05-05..05-09) show the drag
   was bug-era full-notional churn — XRP→LINK→ADA→BTC+DOT→BTC→ADA on
   consecutive days, including three fires in 6h on 05-06 (stale-data
   rank flip-flop + multi-fire cron) and a liquidate→rebuy whipsaw
   within 2 minutes on 05-08. Root causes fixed (C10 Alpaca bars,
   2026-06-09 `--if-due` single-fire), but zero clean signal-trading
   days accrued afterward to prove the fix (in cash from 06-01 on).
3. **Upgrade clock unreachable.** 33%→40% pre-commitment required ≥6
   months of signal-trading days with live Calmar ≥ 2.0; ~28 such days
   accrued in 12 weeks. On regime base rates the clock doesn't complete
   inside a year.

Slot preserved for a successor (candidates as of retirement: A5-Events
pooled sleeve, VIX tail leg, delta-neutral basis carry). Live-performance
detail in `AUDIT_FABLE.md` §2; decomposition method in
`scripts/signal_tracker.py`.

## 2026-04-22 — A4 first-entry cascading bugs (all resolved same session)

When BTC first crossed its 125d MA on 2026-04-22 and A4 entered positions
for the first time, four latent bugs surfaced in cascade. Took 5
preview/execute attempts before clean fills; ~$247 realized slippage.

1. **Concurrent yfinance cross-contamination**. Multiple `yf.download`
   calls during API startup shared a single response payload across
   threads; crypto cache ended up as `[XLE, ^VIX]`, VIX cache got IWM
   values, spy_filter got an extra EFA column. `CryptoMomentum` preview
   returned `{XLE: 0.5}` as a target. Fix: `threading.Lock` around
   `yf.download` in `data/pipeline.py`, returned-column verification
   (reject if returned ≠ requested), cache-read schema checks across
   `download_and_cache` / `download_crypto_prices` / `download_btc_prices`
   / `download_vix`, stricter plausibility bands. SPY floor lowered $50 → $40
   to admit the 2009-03-09 auto-adjusted low ($49.81).

2. **Alpaca rejects `time_in_force="day"` for crypto** — crypto requires
   `gtc` or `ioc`. `execution/rebalance.py` now picks `gtc` for crypto.

3. **Position symbol mismatch**. Alpaca's position API returns `BTCUSD`
   (no slash) but orders/quotes use `BTC/USD`. Rebalance diff treated them
   as different assets and wanted to sell all BTC + rebuy. Fix:
   `normalize_alpaca_position_symbol` in `data/crypto.py`, applied inside
   `get_position_map` + `get_positions`.

4. **Crypto price drift between preview and fill**. ETH moved +2% in
   seconds between preview ($2,396) and submit ($2,445);
   `qty × fill_price > available_cash` → 4 "insufficient balance" rejects.
   Fix: notional (dollar-amount) orders for crypto buys via
   `OrderRequest.notional`. `compute_rebalance` caps total crypto-buy
   notional to 99.9% of live cash and scales proportionally; sells still
   use `qty`. Equity orders unchanged.

Same-session dashboard polish: post-execute auto-refresh of
summary/positions, error/warning toasts 20s (info 10s), rebalance
result card persists with explicit "New Preview" reset button.

## 2026-04-27 — Empty-cache write+read protection

yfinance with no internet returned column-correct, row-empty DataFrames,
slipping past the existing coverage gate and overwriting four healthy
caches (etf_prices, spy_filter, vix, btc_prices) with header-only files.
Fix: `download_with_retry` raises on 0-row downloads (write-side guard,
single chokepoint); each of the five cache loaders treats `len(cached) == 0`
as invalid and falls through to re-download (read-side guard, inlined
consistently rather than abstracted into a shared helper).

## 2026-04-20 — Strategy-discovery framework

Walk-forward REFIT (Test 6, non-gating) added to validation pipeline.
Per-window grid search on adapter-defined `refit_param_grid`; PASS if
defaults within 10% of refit or better, REVIEW only if refit stably beats
defaults by >20%. A1 + A2 currently PASS — literature defaults are not
demonstrably suboptimal. Replaces the old practice of lifting 15-year-old
academic parameters wholesale.

## 2026-04-20 — Stock-universe coverage gate

Was previously "≥80% of all days since 2010," which locked out every
post-2013 IPO / recent S&P addition. Replaced with **trailing 500 trading
days ≥80% non-NaN** so recent adds (VRT, LITE) can enter once they have
~2y of history, without corrupting backtests (pre-IPO NaN rows propagate
to NaN ranks → excluded from selection for periods before the ticker
existed).

## 2026-04-23 — `strategies/portfolio.py` split

Per DEPLOYMENT_PLAN.md §Phase 0: split into `portfolio_config.py`
(LIVE surface — PORTFOLIOS dict + factory maps + filter computation,
zero imports from backtesting/ or mode2/) + `portfolio_backtest.py`
(RESEARCH surface — backtest runners + vol-scaling math). Original
`portfolio.py` is a re-export shim preserving import paths.
`api/research/backtests.py` and `api/research/strategies.py` moved out
of `api/routes/` for the same reason — they import from `backtesting/`
and won't ship to Fly.

## 2026-04-21 — Sharpe deemphasis

Prior framework gated on OOS Sharpe ≥ 1.0; this is the wrong objective
function for a 3-5 year wealth compounder (Sharpe penalizes upside vol
and normalizes absolute return magnitude). Sharpe still shown on reports
as informational context but not gated. Primary gates are CAGR + MaxDD
+ Calmar. See `VALIDATION.md`.
