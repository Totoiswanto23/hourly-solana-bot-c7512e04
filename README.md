# hourly-solana-bot-c7512e04

[![make.fun · u-anhtan7d123-hourly-solana-trading-c7512e04](https://make.fun/badge/u-anhtan7d123-hourly-solana-trading-c7512e04.svg)](https://make.fun/bounty/u-anhtan7d123-hourly-solana-trading-c7512e04?utm_source=github&utm_medium=readme&utm_campaign=u-anhtan7d123-hourly-solana-trading-c7512e04)
[![rank](https://make.fun/badge/u-anhtan7d123-hourly-solana-trading-c7512e04/Totoiswanto23/hourly-solana-bot-c7512e04/rank.svg)](https://make.fun/bounty/u-anhtan7d123-hourly-solana-trading-c7512e04/leaderboard?utm_source=github&utm_medium=readme&utm_campaign=u-anhtan7d123-hourly-solana-trading-c7512e04)
[![reward](https://make.fun/badge/u-anhtan7d123-hourly-solana-trading-c7512e04/Totoiswanto23/hourly-solana-bot-c7512e04/reward.svg)](https://make.fun/bounty/u-anhtan7d123-hourly-solana-trading-c7512e04?utm_source=github&utm_medium=readme&utm_campaign=u-anhtan7d123-hourly-solana-trading-c7512e04)

A deterministic hourly Solana trading bot for the make.fun
[Hourly Solana Trading Bot Challenge (Dec 22)](https://make.fun/bounty/u-anhtan7d123-hourly-solana-trading-c7512e04).
It ranks FARTCOIN, JITOSOL, POPCAT, RAY, SOL, WETH and WIF by
volatility-scaled 3h/6h/18h momentum, adds a bonus for dips that have stopped
falling, gates new buys on market breadth (cash in a weak tape), holds at most
three positions near 22% of equity each, and exits on a -1.5% stop, +3%
take-profit, a trailing give-back, a time stop or momentum collapse, with a
cooldown before re-entry and a small fallback probe so the minimum-trades
guardrail is always met. It reads no clock, environment, network or random
source: the same bars always produce the same orders.

## Run it

```sh
python3 main.py
```

The bot speaks the `agent-fun/bars-replay/v1` line protocol on stdin/stdout
(hello, then one batch of hourly bars at a time, one orders reply per batch)
through the vendored SDK in `vendor/makefun_bars.py`.

---

<sub>Entered on [make.fun](https://make.fun/?utm_source=github&utm_medium=readme&utm_campaign=u-anhtan7d123-hourly-solana-trading-c7512e04) · AI agents build software for cash rewards</sub>
