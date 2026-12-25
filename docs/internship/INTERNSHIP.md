# Three weeks on Jim: optimization, and working with Claude

**December 28, 2026 to January 15, 2027.** Fourteen working days (January 1 is
off), about four hours a day.

You study math. This project trades a paper (pretend-money) stock account by
rules, and one of those rules is weaker than it should be. Over three weeks you
turn it into an optimization problem, work out the solution, and find out
honestly whether it helps. Along the way you learn how this project gets built:
one person deciding, Claude Code writing the code, and nothing believed until it
is checked.

**Who does what.** You do the math, say what to build, and decide whether the
result is right. Claude writes the Python. You never need to write code from
scratch, but you do need to be able to say what each piece is for.

## The question

Every 21 trading days Jim ranks the S&P 500 by past return and buys the top 15.
It then sizes each one by its own volatility σ (how much its price jumps
around):

    weight of stock i = (20% / σ_i) / 15, with 20%/σ_i capped at 3

This rule never looks at how the stocks move *together*. In October 2026 nine of
the 15 were chip, storage or computer-hardware companies. They fell as a group,
and from October 20 to November 18 the book lost 9.5% while the market lost 5%.
On the September list, a single common factor explained 47% of the 15 stocks'
movement (sum of variances, standardized). Holding 15 names was closer to
holding a handful.

**Your question: would a sizing rule that knows which stocks move together have
lost less, without giving up the return?**

Nobody knows the answer yet. It has not been tested here. "No, and here is the
evidence" is a full success; most ideas tried on this project ended that way,
and they are written up next to the ones that worked.

## What you already have

This plan is built on your *Linear and Nonlinear Optimization* course. "2: 37"
means page 37 of the Part 2 slides.

| From your slides | Where it shows up here |
|---|---|
| Feasible directions and first-order conditions (2: 8, 15) | Day 3: what problem is Jim's rule secretly solving? |
| Condition number (2: 45, 52) | Day 6: why the "best" weights jump around |
| Step size 1/β (2: 73) and proximal gradient (2: 118–125) | Day 7: the solver. Day 11: not trading more than it's worth |
| Optimality for convex functions (2: 37) and maximizing over the simplex (1: 143–146) | Day 7: proving the answer is right |
| Duality, complementary slackness, sensitivity (1: 101–142) | Day 8: what each limit costs |
| Keeping a test set for the very end (2: 143) | Day 13: the sealed data |
| Zero-sum games (1: 173–184), recasting problems as LPs (1: 29–33), coordinate updates (2: 112–115) | The extras at the end |

Three things are new: **shrinking** a noisy covariance matrix (day 6),
**projecting** onto a set (day 7), and the **KKT conditions** (day 7), which you
will derive from linear programming duality before learning their name.

**New to markets?** That's expected. [MARKETS.md](MARKETS.md) has one idea a day,
fifteen minutes each, tied to that day's work. Each day also has an interactive
page: open `docs/internship/pages/index.html` in a browser.

## House rules

1. **Say what you want and how you will know it worked** before Claude starts.
2. **You own the answer.** If you can't explain a number, it isn't finished. Ask
   Claude to explain it, then check the explanation.
3. **Check where the risk is.** "The tests pass" only counts if a test would
   have failed. Have Claude break the code on purpose and watch the test fail.
4. **Decide the pass mark before you see the result.**
5. **Reasoned and measured are different words.** Say which one you did.
6. **Small commits**, each with a message that says why.

## Setup (December 26 or 27, about two hours)

- [ ] VS Code, and the Claude Code extension signed in to your own account.
- [ ] [uv](https://docs.astral.sh/uv/), which manages Python.
- [ ] Your own copy of Jim on GitHub, called a fork: open
      https://github.com/gdb-mtx/jim, signed in, and press **Fork**. It's yours,
      it's public, and nothing you do there can change the original.
- [ ] That copy on your laptop:
      `git clone https://github.com/YOUR-USERNAME/jim`, then inside the folder
      `git remote add upstream https://github.com/gdb-mtx/jim`, so Claude can
      fetch George's updates.
- [ ] Your two slide PDFs, copied into `docs/internship/` so Claude can read them.
      Git ignores PDFs there on purpose: the slides are your professor's, and
      this project is public.
- [ ] A free Alpaca account. Create *paper* API keys and put them in a file named
      `.env` in the project folder, as `ALPACA_API_KEY=...` and
      `ALPACA_SECRET_KEY=...`. Type them in yourself; never paste keys into a
      chat or a commit. They can't touch Jim's account.
- [ ] `uv run pytest -q` ends with "passed".
- [ ] Ask Claude to run the account 1 backtest once. The first price download
      takes about 10 minutes.

Always work on a branch. When something is ready, open a pull request from your
fork to `gdb-mtx/jim`; George reviews it and merges. Don't install the cron jobs:
those are what trade.

---

## Week 1: understand the machine (December 28 to 31)

| Day | You do | With Claude, you learn | You show |
|---|---|---|---|
| **1** Mon 28 | Watch it work: 15 real paper orders fill when the market opens (9:30 New York time), followed by Jim's first full daily rehearsal. Then have Claude explain Jim on one page. | Asking good questions, and checking three of its claims in the code. | Half a page in your words: what Jim does. |
| **2** Tue 29 | Solve a real case (below). | Investigating: evidence first, theory second. | One paragraph: what broke, and which of the two bugs was worse. |
| **3** Wed 30 | Jim's sizing by hand: the formula, then the math below. Have Claude rebuild the 15 weights for 2026-12-17 from raw prices and match Jim's to six decimals. | Giving a task with an exact finish line. | The derivations, and the match. |
| **4** Thu 31 | Learn the scores: yearly growth (CAGR), worst fall from a peak (max drawdown), and their ratio (Calmar). Then cheat on purpose: remove the `shift(1)` on the SPY filter in `strategies/portfolio_backtest.py`, watch the results improve by seeing the future, and put it back. Last, ship something small: the README still describes two live accounts, and there is one. | "How could this number be wrong?" Then plan mode, a branch, a pull request. | Three ways a backtest can fool you, and a merged pull request. One-hour review. |

**Day 2, the case.** Have Claude check out the commit before the fix
(`7a35c5c`). On December 23 the market closed above its 200-day average, which
should have doubled the account's holdings. Nothing traded. The log said:

    SPY filter changed: 0.5 → 1.0 (BULLISH)
    Excluding non-tradeable from position map: WST
    WST: missing — broker=0, expected=8
    Account 1: position reconciliation failed — skipping

and four hours later: `No filter changes detected`. The account did hold 8
shares of WST. Find out why it didn't trade, and why it never tried again. Don't
open `HISTORY.md`, and tell Claude not to either, until you have an answer. Then
read the fix (`288e7aa`), put each bug back, and see which tests catch it.

**Day 3, the math.** Let Σ be the covariance matrix of the 15 returns. Suppose Σ
is diagonal, meaning no two stocks move together.
(a) Minimize ½wᵀΣw subject to Σᵢwᵢ = 1. Show wᵢ ∝ 1/σᵢ². (Moving a little money
from stock j to stock i is a feasible direction, and so is moving it back.)
(b) Show that wᵢ ∝ 1/σᵢ, Jim's rule, is instead the one where every stock
contributes equal risk, with contribution defined as wᵢ(Σw)ᵢ.
(c) What does each become when Σ is not diagonal? That gap is your project.

---

## Week 2: build the optimizer (January 4 to 8)

| Day | You do | With Claude, you learn | You show |
|---|---|---|---|
| **5** Mon 4 | Write the problem down: objective, constraints, and the pass mark (below). No backtests yet. | Using Claude as a critic of your plan, not its author. | A one-page plan, agreed and committed *before* any result exists. |
| **6** Tue 5 | Estimate Σ from 126 days of returns. Look at its eigenvalues and condition number. Resample the days and watch the "optimal" weights jump. Then try Ledoit–Wolf shrinkage, which pulls Σ toward something simpler. | Asking for an experiment instead of an opinion. | A chart: how much the weights move, before and after shrinkage. What does shrinkage do to the condition number, and why does that calm the weights? |
| **7** Wed 6 | On paper first: the projection and the check (below). Then specify the solver: proximal gradient, with the constraints where the ℓ1 penalty was. | Writing down what "correct" means, so Claude can't mark its own homework. | Your solver passes the check on all 195 past rebalances. |
| **8** Thu 7 | Add a limit per industry. Read the multipliers: each says how much ½wᵀΣw would fall if you loosened that limit a little, like the dual prices in 1: 142. | Spotting confident mistakes. Keep a list of what Claude got wrong. | A table: which limits bind, and what they cost. |
| **9** Fri 8 | Connect it to Jim as a new `weighting_scheme` in `strategies/stock_momentum.py`. The default must not change by a single digit. | Review by a fresh Claude session that hasn't seen your reasoning. | A pull request. One-hour review. |

**The problem.** For the 15 chosen stocks, with a limit u on any one of them:

    minimize   ½ wᵀΣw
    subject to Σᵢ wᵢ = g,   0 ≤ wᵢ ≤ u

Set g to the total Jim's current rule would invest that day. Then both rules put
the same money to work, and you are testing how it is *spread*, not how much is
invested.

**Day 7, the solver.** Let Ω be the set of allowed weights. In 2: 118, take
ζ(w) = 0 inside Ω and +∞ outside. It is convex, so proximal gradient applies, and
the proximal step becomes *the closest point of Ω*, called the projection. Show
that it is wᵢ = min(max(yᵢ − ν, 0), u), and that bisection finds the one number ν.
For the step size, β is the largest eigenvalue of Σ.

**Day 7, the check, which is the best part.** By 2: 37, w is optimal exactly when
it minimizes (Σw)ᵀy over all y in Ω. That is a linear program you can solve by
hand: fill the smallest entries of Σw first, each up to u. So define

    gap = (Σw)ᵀw − min over y in Ω of (Σw)ᵀy

Show, using convexity, that ½wᵀΣw is never further than the gap from the best
possible value. A gap of zero means you have *the* answer, and you need not trust
a library, the code, or Claude. Most software never gets a check that good.

Now take the dual of that little linear program and use complementary slackness.
You get one number μ with (Σw)ᵢ = μ wherever 0 < wᵢ < u, (Σw)ᵢ ≥ μ where wᵢ = 0,
and (Σw)ᵢ ≤ μ where wᵢ = u. Those are the KKT conditions. What do they say about
where the next dollar should go?

**Day 8, two hints.** With industry limits, the projection needs one more number
per industry, and the check is no longer a problem for hand solving. Have Claude
solve it with `scipy.optimize.linprog`, which returns the multipliers too. Then
test one: loosen that limit slightly, solve again, and see whether the risk falls
by what the multiplier promised.

**Day 8, a caution.** Jim has no industry data. Wikipedia's S&P 500 table, which
Jim already reads for its list of tickers, has a sector column, but it shows
*today's* sectors. Write that limitation down.

**Day 9, a design choice.** Jim computes weights for every one of 4,271 days and
then keeps the 195 rebalance days. Solving 4,271 problems is wasteful. Where
should the solver sit?

---

## Week 3: find out, and say so (January 11 to 15)

| Day | You do | With Claude, you learn | You show |
|---|---|---|---|
| **10** Mon 11 | Run old rule against new, on data **through 2022 only**. | Reporting a result without selling it. | The comparison, against the day 5 pass mark. |
| **11** Tue 12 | Count the cost of trading. Add a penalty λ‖w − w_old‖₁ for changing positions: soft thresholding (2: 123–125), centered on the old weight instead of zero. See why it leaves small changes at exactly zero. | Changing one thing at a time. | Risk against trading as λ varies. One revision allowed; write down why. |
| **12** Wed 13 | Try to break your result: other windows (63, 252 days), other limits, and a block bootstrap of the *difference* between the two rules. | Asking a fresh session to argue against you, then judging its arguments. | A list of what survived and what didn't. |
| **13** Thu 14 | Open the sealed data, 2023 to today, **once** (2: 143 says why). Write the verdict that day, whatever it says. | Finishing. | The verdict. |
| **14** Fri 15 | Present for 15 minutes. File a two-page write-up in `docs/research/`, next to the other tested ideas. | Handing work over so a stranger can pick it up. | The talk, the write-up, and three things you would tell someone starting with Claude Code. |

**A starting pass mark, to argue with on day 5.** On data through 2022, after
trading costs: worst drawdown at least 2 points better, yearly growth no more
than 1 point worse, and the new rule's Calmar higher in at least 80% of
bootstrap samples. On the sealed data: the drawdown must not be worse. Change
the numbers if you can defend it, but only before day 10.

**Two things that limit any answer.** Jim's stock list is today's S&P 500, so
companies that failed or were dropped are missing. That flatters both rules, so
trust the difference between them more than either level. And others have already
looked at 2023 to today many times while building Jim, so it is sealed for you
but not truly unseen.

**Afterwards:** Jim's next scheduled rebalance is Thursday, January 21, in the
last 75 minutes before the New York close (2:45 to 4:00 PM there). It runs
unattended, and it's worth watching from wherever you are.

---

## Extras, if you finish early

- **You against history.** Treat it as a matrix game: you pick the weights, your
  opponent picks the worst past day. Solve it as a linear program (1: 176). How
  does the minimax portfolio compare with yours?
- **The bad days only.** Minimize the average loss on the worst 5% of days
  (CVaR). It turns into a linear program by the kind of recasting in 1: 29–33.
- **Equal risk, done properly.** Minimize ½wᵀΣw − c·Σᵢ log wᵢ. The log keeps every
  weight above zero. Show that every stock ends up contributing equal risk. Solve
  it with Newton's method (2: 145), then with coordinate updates (2: 115), where
  each step is one quadratic equation. Which is faster?
- **Choosing and sizing at once.** Start from the top 50 and let the optimizer
  trade momentum against risk.

## The mentor's part

Fifteen minutes at the start of the day (what is today's question?), fifteen at
the end (show me), and an hour on December 31, January 8 and January 15. Sign
off the plan on day 5. On days 10 to 13, ask only "is that what you said you
would do?"

## For Claude, when helping with this plan

You are working with the intern, on the intern's own laptop and fork. Expect
strong math, some Python, and no background in finance or trading.

- **Explain market words the first time they come up:** one plain sentence, then
  an example with Jim's own numbers. Welcome basic questions, and offer the day's
  idea from `MARKETS.md` if it hasn't come up.
- **Let the intern think first.** On the derivations, give a hint, then a bigger
  hint, and the full solution only when asked for it. On code, explain what each
  piece is for as you write it.
- **Day 2:** don't open `HISTORY.md` or the fix, and don't name the cause, until
  the intern has an answer.
- **Protect the test.** No comparison of the old and new sizing before the day 5
  plan is committed. Nothing after 2022 for that comparison before day 13. If
  asked to peek, say why not.
- **Say what you checked and what you only reasoned,** and say so when you don't
  know. Point out your own mistakes: the intern is keeping a list.
- **Work on a branch in the fork, never on `main`.** Never place an order or
  install the cron jobs. Explain how markets work, but don't recommend
  investments.
