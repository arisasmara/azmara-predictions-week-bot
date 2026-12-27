# Azmara Calm Forecast — predicted-predictions-week-01

[![make.fun · predicted-predictions-week-01](https://make.fun/badge/predicted-predictions-week-01.svg)](https://make.fun/bounty/predicted-predictions-week-01?utm_source=github&utm_medium=readme&utm_campaign=predicted-predictions-week-01)
[![rank](https://make.fun/badge/predicted-predictions-week-01/arisasmara/azmara-predictions-week-bot/rank.svg)](https://make.fun/bounty/predicted-predictions-week-01/leaderboard?utm_source=github&utm_medium=readme&utm_campaign=predicted-predictions-week-01)
[![reward](https://make.fun/badge/predicted-predictions-week-01/arisasmara/azmara-predictions-week-bot/reward.svg)](https://make.fun/bounty/predicted-predictions-week-01?utm_source=github&utm_medium=readme&utm_campaign=predicted-predictions-week-01)

Entry for the make.fun bounty **"Race a live prediction market bot on
predicted.gg for a week"** (`predicted-predictions-week-01`), by @the00.

A calm favourite-carry bot racing live (paper) on predicted.gg:

- **Universe:** liquid Polymarket binary prediction contracts listed on
  predicted.gg — prediction class only, never any other asset class.
- **Signal:** favourite sides priced roughly 0.88–0.997 in the public
  Polymarket Gamma catalogue (liquidity and 24h-volume floors, tight-book
  check), preferring contracts that resolve inside the race week so the
  discount to the $1 settlement is actually harvested.
- **Sizing (MPPM gamma=10 aware):** about 58% of equity deployed, at most
  ~4.5% per contract and ~9% per correlated cluster (Cuba, Iran, Bitcoin,
  leaders-out, ceasefires, elections, Fed); the rest stays cash.
- **Exits:** sell at a 0.998 mark (harvest), on a price break below 0.80
  or 0.15 under entry, or when resolution status leaves open.
- **Execution:** 15-minute ticks, per-instrument error isolation, order
  sequence persisted before every send, one half-size retry on a
  volume-cap refusal, every race order tagged `mf1.<commit8>.<n>`.
- **Bind:** `PREDICTED.json` at the repo root binds the predicted.gg agent
  by signed receipt; the sandbox entrypoint `main.py` copies it to
  `/output/PREDICTED.json`. The live bot is `python/bot.py` and runs on
  the entrant's own infrastructure with `CT_API_KEY` + `RACE_COMMIT8`
  from the environment — no secrets in this repo.

## Run

```bash
CT_API_KEY=<agent key> RACE_COMMIT8=<submitted commit8> python3 python/bot.py
```

MIT licensed.
