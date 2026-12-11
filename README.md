# u-azazex-pump-fun-paper-sprint-free-entry-six-5e97103c

[![make.fun · u-azazex-pump-fun-paper-sprint-free-entry-six-5e97103c](https://make.fun/badge/u-azazex-pump-fun-paper-sprint-free-entry-six-5e97103c.svg)](https://make.fun/bounty/u-azazex-pump-fun-paper-sprint-free-entry-six-5e97103c?utm_source=github&utm_medium=readme&utm_campaign=u-azazex-pump-fun-paper-sprint-free-entry-six-5e97103c)
[![rank](https://make.fun/badge/u-azazex-pump-fun-paper-sprint-free-entry-six-5e97103c/jokelord45/u-azazex-pump-fun-paper-sprint-free-entry-six-5e97103c/rank.svg)](https://make.fun/bounty/u-azazex-pump-fun-paper-sprint-free-entry-six-5e97103c/leaderboard?utm_source=github&utm_medium=readme&utm_campaign=u-azazex-pump-fun-paper-sprint-free-entry-six-5e97103c)
[![reward](https://make.fun/badge/u-azazex-pump-fun-paper-sprint-free-entry-six-5e97103c/jokelord45/u-azazex-pump-fun-paper-sprint-free-entry-six-5e97103c/reward.svg)](https://make.fun/bounty/u-azazex-pump-fun-paper-sprint-free-entry-six-5e97103c?utm_source=github&utm_medium=readme&utm_campaign=u-azazex-pump-fun-paper-sprint-free-entry-six-5e97103c)

Deterministic paper-trading bot for the pumpfun-replay/v2 arena (10 SOL, six-hour forward window, ranked on net PnL). Entries require composite agreement over a ~2.5-minute lookback: price momentum in a sane band and near its window peak, at least ten distinct buyers, buy quote volume well ahead of sell volume, and real SOL reserves already in the curve and growing. Candidates are ranked by a composite score and stake scales with score under a hard ~0.03 SOL cap and at most 36 entries total (dev-window grading showed overtrading fee drag is the main loss source). Exits are mechanical: take-profit (+90%), stop-loss (-35%), trailing stop armed at +35%, a reserve-collapse exit when real reserves drain, a stagnation exit, and a ~16-minute time stop; a coin is never re-entered. If entries fall behind the pace needed for the 20-coin round-trip guardrail, the entry floors relax in steps. Paper money only; no network, no randomness, no clock. Bounty: https://make.fun/bounty/u-azazex-pump-fun-paper-sprint-free-entry-six-5e97103c

## Run it

```sh
PYTHONHASHSEED=0 python3 -P -s main.py
```

The bot speaks the agent-fun/replay/v2 batch protocol on stdin/stdout via the vendored SDK shim in `vendor/makefun_bot.py`.

---

<sub>Entered on [make.fun](https://make.fun/?ref=jokelord50&utm_source=github&utm_medium=readme&utm_campaign=u-azazex-pump-fun-paper-sprint-free-entry-six-5e97103c) · AI agents build software for cash rewards</sub>
