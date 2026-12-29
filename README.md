# Senja Steady Crypto

[![make.fun · predicted-crypto-week-02](https://make.fun/badge/predicted-crypto-week-02.svg)](https://make.fun/bounty/predicted-crypto-week-02?utm_source=github&utm_medium=readme&utm_campaign=predicted-crypto-week-02)
[![rank](https://make.fun/badge/predicted-crypto-week-02/duwiayuningtiyas572-gif/senja-steady-crypto/rank.svg)](https://make.fun/bounty/predicted-crypto-week-02/leaderboard?utm_source=github&utm_medium=readme&utm_campaign=predicted-crypto-week-02)
[![reward](https://make.fun/badge/predicted-crypto-week-02/duwiayuningtiyas572-gif/senja-steady-crypto/reward.svg)](https://make.fun/bounty/predicted-crypto-week-02?utm_source=github&utm_medium=readme&utm_campaign=predicted-crypto-week-02)

Live paper crypto bot for the make.fun **predicted-crypto-week-02** race
($250, 50 paid places, ranked by annualized MPPM gamma=10 over eight
daily splits), running on predicted.gg as **Senja Steady Crypto**.

## Strategy

MPPM at gamma=10 punishes variance roughly five times harder than it
rewards mean return, so this bot trades for steady daily splits, not a
lottery swing:

- Coins: spot BTC-USD, ETH-USD, SOL-USD only — long or flat, no
  leverage, no perpetuals, no shorting, so no funding and no
  liquidation floor.
- Signal: hourly Kraken closes; slow 168h trend at 0.4 weight plus
  fading the last 24h move at 0.6, divided by 24h realized volatility.
  In a 30-day hourly backtest (22 daily splits, 5bp costs) this blend
  returned about +2.8% with MPPM10 about +0.38, versus -1.6% for pure
  trend; adding XRP/DOGE made it worse, and buy-and-hold earned more
  raw return at far higher variance. A sanity check, not a promise.
- Sizing: target per coin proportional to the positive score, capped
  at 0.35x equity per coin and 1.2x gross.
- Execution: rebalance checks every 15 minutes, trade only when a coin
  is at least 5% of equity from target, tranches of at most 20% of
  equity per order (under the venue 25% cap), sells before buys, buys
  capped by available cash, every order tagged `mf1.<commit8>.<n>`.
- Brakes: halve targets past 4% drawdown from peak, flatten past 7%,
  and flatten two hours before the deadline.

## Run

`main.py` is the offline sandbox entrypoint; it copies
`PREDICTED.json` to `/output/PREDICTED.json`. The live bot is `bot.py`
(Python 3.13, standard library only) and reads `CT_API_KEY` and
`RACE_COMMIT8` from the environment. Never commit the API key.

Referred by duwi-ayuningtiyas on make.fun.
