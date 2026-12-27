# Paper Trader

A bot that checks the 120 most-traded coins on Binance every hour and trades them with pretend money. Every trade is public at [prideandproduct.com/paper-trader](https://prideandproduct.com/paper-trader/).

It has no exchange account and no keys, and it can't place a real order. Not investment advice.

## Rules

It buys when the last hour closed above its 7-day high, on at least 1.5 times normal volume, with the 50-hour average above the 200-hour average for both the coin and Bitcoin. It sells at a stop 6 ATRs below the highest close, or after 14 days. Each trade risks up to 1% of the account and uses up to 10%, with 10 open at most. Each side pays 0.1% in fees and 0.1% in slippage. All the numbers are in `CFG` in `engine.py`.

Stablecoins, gold, wrapped coins and tokenized stocks are skipped.

## What the backtest says

170 days to 27 December 2026, on the 120 most-traded coins at that date:

| | Return |
|---|---|
| This bot | −16.5% |
| Holding Bitcoin | −23.3% |
| Random entries, same exits (20 runs) | median −8.0%, from −27.7% to +25.8% |

The entry rules haven't beaten random entries. I compared five rule sets, picked the best on the first 85 days (−1.6%), and checked it on the last 85 (−16.9%, Bitcoin −41.7%). Using today's popular coins flatters all of these results.

## Run it

Python 3.12, nothing to install.

    python -m unittest     # tests
    python bot.py          # one hourly run, saved in data/
    python backtest.py     # the comparison above

GitHub Actions runs `bot.py` at seven minutes past each hour. GitHub sometimes starts late or skips a run. Stops are then checked against the 5-minute prices that were missed, and no late buys are made for the missed hours.
