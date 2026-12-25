# Fifteen minutes a day on markets

You don't need to know any finance to start. Each day has one idea, tied to that
day's work in [the plan](INTERNSHIP.md), and one thing to try with Claude. This
is about how markets work, not about what to buy.

**Every day has its own interactive page.** Open `pages/index.html` in a browser
and pick the day. Play with it before you start, or come back to it afterwards.

**No question is too basic.** Ask "what does that mean, with an example from
Jim?" as often as you like. Keep a file called `glossary.md`: each new word, in
one sentence of your own. If you can't write the sentence, ask again.

**Keep the sealed data sealed.** Until day 13, stop at the end of 2022 for any
question about how Jim's stocks did. SPY alone is fine to look at any time.

## Week 1

### Day 1. Orders

Buying a share means someone is selling it to you. Buyers offer one price,
sellers ask a slightly higher one, and the gap is the *spread*. Jim's 15 orders
waited over the weekend, so they fill at Monday's opening prices, not
Thursday's.

**Try it:** After the open, buy one share of SPY by hand on Alpaca's website, in
your own paper account. What price did you see, and what did you get? Then, with
George, compare Jim's 15 fills with Thursday's closing prices.

### Day 2. The market

The S&P 500 is about 500 large US companies, weighted by size. SPY is a fund
that holds all of them, so its price stands in for the market. Jim halves its
holdings while SPY is below its own 200-day average.

**Try it:** Chart SPY and that average since 2005. When did stepping back help,
and when did it only cost money?

### Day 3. Volatility

How far a price typically moves in a day. It says nothing about direction. It is
usually quoted per year: the daily figure times √252, because a year has about
252 trading days.

**Try it:** Which of the 15 stocks is calmest, and which is jumpiest? Then
derive the √252. What did you have to assume?

### Day 4. Losses weigh more than gains

Lose 50% and you need 100% to get back. That's why the worst fall gets its own
score.

**Try it:** List SPY's five worst falls since 2005 and how long each took to
recover. Would you have held on?

## Week 2

### Day 5. Momentum

Stocks that rose most over recent months have tended to keep rising for a while.
It is one of the best documented patterns in finance, and one of the most argued
about. It also crashes: when the mood turns, past winners fall together.

**Try it:** Have Claude argue that momentum is real, then that it's luck or
hidden risk. Which case was stronger?

### Day 6. Diversification

Holding many stocks only protects you if they don't move together, and in a
panic they do.

**Try it:** Compare the average correlation between large US stocks in 2017 and
in March 2020.

### Day 7. Risk against return

In 1952 Harry Markowitz turned investing into an optimization problem: the least
risk for a given expected return. Yours is his problem with the return part left
out.

**Try it:** Why leave it out? Estimate one stock's average yearly return from
ten years of prices, with a margin of error.

### Day 8. Industries

Companies in the same business get the same news, so they move together.

**Try it:** Through 2022, which industry filled Jim's list most often? What was
happening in the world at the time?

### Day 9. Cash and borrowing

Jim isn't always fully invested, and cash is the calmest thing to hold. Going
above 100% means borrowing from the broker; the backtest charges 5.5% a year for
it.

**Try it:** On the rebalances through 2022, how often was Jim less than half
invested? How often was it borrowing? What was the market doing?

## Week 3

### Day 10. Luck

Test enough ideas and one will look brilliant by chance.

**Try it:** Simulate 100 strategies that are pure coin flips, over 13 years. How
good does the best one look? What does that say about a good backtest?

### Day 11. The cost of trading

Alpaca charges no commission, but you still pay the spread, and a large order
moves the price against you. Jim assumes 0.05% each time the whole portfolio is
replaced.

**Try it:** At Jim's usual pace, what does that add up to in a year? What if the
real cost were five times higher?

### Day 12. Crises differ

2008 was a banking collapse, 2020 a five-week crash, and 2022 a year of rising
interest rates.

**Try it:** Walk through February and March 2020 week by week: SPY, Jim's
filter, Jim's stocks. When did the filter react, and what had already been lost?

### Day 13. Who is on the other side?

Every time Jim buys, someone else chose to sell. Once a rule is well known,
others trade it until the profit shrinks.

**Try it:** Give three reasons an advantage could last anyway. Does Jim have any
of them?

### Day 14. Real money

Paper trading leaves out taxes, the effect of your own orders, and nerves. Jim
holds a stock for a month or so, and US gains on anything held a year or less
are taxed like wages.

**Try it:** What would have to be true before you put real money into this?
Compare your list with the one in `CLAUDE.md`.
