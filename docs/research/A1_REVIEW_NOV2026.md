# A1 review: measured window 2026-09-21 → 2026-11-30

> **STATUS (2026-11-30):** Execution parity **PASSED**: after accounting,
> live tracks its backtest closely and every gap has a cause. The
> real-money gate is **NOT MET**: A1 trails SPY by 6.3pp over three cycles,
> because the strategy hit a momentum crash in AI-hardware names. A1 stays
> on paper and is not retired. Next steps are ordered at the bottom.

## Window

Live-tracking clock 2026-09-21 (`LIVE_CLOCK_START`): the first automated
cycle after the 09-09 grid-phase fix. Everything earlier traded stale
rankings and is excluded. It runs to the 11-30 close: 49 sessions.

- Rebalances: 09-22 (the 09-21 slot was lost to a closed lid), 10-20, 11-18.
  All three ran unattended.
- SPY-filter flips: to half exposure on 11-25, back to full on 11-30.

## Result

| | 09-21→10-20 | 10-20→11-18 | 11-18→11-30 | **Window** |
|---|---|---|---|---|
| A1 live | −1.24% | −9.54% | −1.04% | **−11.59%** |
| A1 backtest (scorecard signal) | −3.01% | −9.97% | +0.26% | **−12.45%** |
| SPY | −0.58% | −5.05% | +0.37% | **−5.25%** |

Alpha vs SPY: −6.3pp as reported, −5.8pp corrected for the SNDK split. The
backtest of the same strategy trailed SPY by 7.2pp. The loss is the
strategy's, not the execution's.

## From the backtest to live

| Step | Return | Effect |
|---|---|---|
| Backtest (scorecard signal) | −12.45% | |
| Charge margin interest only when A1 actually borrows | −12.16% | +0.29 |
| Live's vol scalar (fixed per cycle; the backtest resizes daily) | −12.37% | −0.21 |
| SPY-filter flip 4 sessions late (lid closed 11-19→11-24) | −12.97% | −0.60 |
| Whole-share rounding: live 7–14% under-invested at every rebalance | | ≈ +1.1 |
| Holding shares vs daily reset (+0.1), trade timing, unexplained | | ≈ +0.9 |
| **Live, SNDK split corrected** | **−11.00%** | |
| SNDK 8-for-1 split (11-20) never applied by Alpaca paper | −11.59% | −0.59 |

The VIXY tail pilot (account 3) lost a further $801 realized over two round
trips, about 0.75% of A1. The rounding gain is luck of direction: being
under-invested helps in a falling market and hurts in a rising one.

## What drove the loss

Average return of each cycle's holdings over the cycle:

- **09-22→10-20, −9.0%:** SNDK −28%, STX −27%, INTC −26%, WDC −22%, MU −18%,
  DELL −16%, TER −16%, AMD −14%, LITE −13%. Refiners and MRNA were up.
- **10-20→11-18, −23.7%:** SNDK −43%, INTC −40%, MRVL −39%, LITE −33%,
  DELL −32%, TWLO −24%, STX −24%, FTNT −23%, MU −21%, MPC −21%, VLO −21%.
- **11-18→11-30, +1.9%:** the ranking rotated into cybersecurity and health
  care (PANW +19%, MRNA +24%, OKTA +11%).

A concentrated momentum book in chip and storage names went through a
momentum crash. SPY stayed above its 200-day average until 11-19, so the
filter had nothing to act on. The macro composite read 4/5 from 11-02,
ahead of both the 11-05 and 11-19/20 drops, but it is alert-only by
design.

How unusual this is for the strategy:

- **Relative to SPY:** the backtest trailing SPY by 7.2pp over 49 sessions
  ranks at the 6th percentile of all 49-session windows since 2011. The
  median is +0.8pp; the worst was −36pp in mid-2020.
- **Drawdown:** the backtest is −15.8% from its 2026-06-22 peak. Its deepest
  point, −17.4% on 11-05, is a new out-of-sample worst (validation on 10-20
  measured −16.5%).
- **Out-of-sample 2023→today, as validated:** CAGR 27.1%, MaxDD −17.4%,
  Calmar 1.56, down from 31.6% / −16.5% / 1.92 on 10-20. All gates still pass.

## Issues found

1. **Late SPY-filter flip (laptop closed): −0.60pp.** SPY closed below its
   200-day average on 11-19 and fell 3.6% on 11-20. Cron didn't fire with
   the lid closed, and the runs that started during brief wakes had no
   network and crashed. The flip landed on 11-25. Flip days are big-move
   days by construction, so a missed session is expensive.
2. **SNDK split not applied by the paper broker: −0.59pp (accounting).**
   A1 holds 10 shares where it should hold 17. It is the only split among
   A1's holdings in the window.
3. **Vol scalar held per cycle: −0.21pp.** The backtest resizes daily, live
   only at rebalances. Live went into the November selloff at 1.5× while
   the backtest had cut to ~1.28×. In the full backtest, holding the
   scalar deepens MaxDD from −19.5% to −22.8%. A resize band of 0.20
   recovers it at ~2.4 extra resizes a year.
4. **Whole-share rounding: 7–14% under-invested at every rebalance.** It
   gained ~1.1pp here because the market fell; it is a tracking error
   either way. R15 assumed under 0.1% CAGR, but A1's per-stock sizes are
   small ($1–4K) and several prices are high.
5. **Backtest margin interest is phantom for A1.** `apply_vol_scaling`
   charges 5.5% on the scalar above 1.0, which assumes a fully invested
   book. A1's weights sum to ~0.2–0.3 now and 0.53 historically, so it
   rarely borrows. Charging only actual borrowing gives out-of-sample
   CAGR 29.8% (vs 27.1%) and Calmar 1.74 (vs 1.56). Validated numbers have
   been understated since the 08-12 financing change.
6. **VIXY pilot is structurally late: −$801.** The signal is the CBOE close,
   so entries fill at the next open, after the spike. Exits sold after the
   fall in volatility. Both round trips lost 8–9%.

## Lessons

- **Speed matters most on the big days.** Filter flips and hedge triggers
  land on large-move days. Missing one session costs more than the
  average day suggests.
- **The SPY filter guards against market drops, not theme crashes.**
- **Paper results need auditing.** Broker corporate actions and
  share rounding both moved the evidence by more than half a point.
- **Check backtest assumptions against the actual book.** The financing
  model was built for A2, which really was 1.2× levered, and silently
  penalized A1.

## Next steps (ordered)

1. **Move the trading jobs to the cloud** (scheduler, filter monitor, tail
   leg; `DEPLOYMENT_PLAN.md`). This is the fix for missed days, and this
   window measures its cost.
2. **Execution fixes:**
   - fractional-share orders, so live invests what the backtest does
   - a split check on held stocks
   - deferring the drift check while orders wait for the open
3. ~~Fix the margin-interest model and re-validate A1.~~ **Done 11-30:**
   PASS at CAGR 29.8%, MaxDD −17.1%, Calmar 1.74 (HISTORY.md 2026-11-30).
4. **Resize positions mid-cycle** when the vol scalar drifts more than 0.20.
5. **Research A1's crash exposure, backtest first and pre-registered:**
   - a cap on stocks per industry
   - residual momentum
   - the macro composite as an A1-specific de-risk trigger. Guard against
     fitting to this one episode.
6. **Stop the VIXY pilot** and run the parked SPY put-ladder comparison. Its
   trigger, the first completed round trip, fired on 11-10.

Real money waits for (1) plus one clean cycle after the fixes in (2).

## Method

One-off computation on 2026-11-30; no harness was committed. Inputs:

- A1's daily equity snapshots (Alpaca closes).
- `run_portfolio("sm_filtered")` with its stages: post-filter, pre-vol
  returns and the daily scalar.
- The stock-momentum weight sums, used to measure actual leverage.
- The rebalance journal: live's vol scalar and filter scalar at each
  rebalance, applied from the following session.
- S&P cache adjusted closes for the per-holding returns.

"Live's vol scalar" and "late flip" re-run the backtest's pre-vol returns
with live's actual scalar and filter path. The rounding effect is the
under-investment at each rebalance times that cycle's return. The
holding-versus-daily-reset effect compares each cycle's target weights
held as shares against weights reset every day.
