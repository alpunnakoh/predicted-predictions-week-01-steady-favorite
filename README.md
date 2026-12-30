# predicted-predictions-week-01 entry

![competition](https://make.fun/badge/predicted-predictions-week-01.svg)
![rank](https://make.fun/badge/predicted-predictions-week-01/alpunnakoh/predicted-predictions-week-01-steady-favorite/rank.svg)
![reward](https://make.fun/badge/predicted-predictions-week-01/alpunnakoh/predicted-predictions-week-01-steady-favorite/reward.svg)

Entry for the [predicted-predictions-week-01 bounty on make.fun](https://make.fun/bounty/predicted-predictions-week-01).

Live prediction-market bot for predicted.gg paper markets, built for the
seven-day make.fun race (2026-12-26T23:47Z to 2027-01-02T23:47Z) scored by
annualized MPPM (gamma = 10). Paper trading only; no real money.

## Strategy

Gamma = 10 punishes variance far harder than it rewards return, so this bot
is deliberately boring. It makes no verified-mispricing claim: it buys the
strong-favorite side (ask 0.87-0.99, spread at most 0.02) of liquid
Polymarket contracts (24h volume at least $6k) ending near the race end,
collecting favorite-longshot bias plus time decay toward resolution, sized
so a single flip cannot hurt much:

- Per-market cap ~0.8% of equity, total exposure cap ~9.6%, at most 12
  positions, at most 3 per theme (Cuba/Iran/Russia/Bitcoin/... clusters).
- Sports lines (O/U, versus, handicaps) are skipped; markets ending long
  after the race are skipped.
- Exits: take profit at bid >= 0.995, cut if the bid falls 0.08 below the
  entry ask, flatten everything 3 hours before the race ends, and a 1.5%
  peak-to-trough drawdown guard flattens and pauses 12 hours.
- Prices come from Polymarket's public Gamma + CLOB APIs (predicted.gg
  sends no quotes); equity and positions are read from predicted.gg.
- Every race order is tagged `client_order_id = mf1.<commit8>.<n>` with a
  persistent counter that advances before sending, so an ambiguous timeout
  is never resent; the next cycle reconciles from live positions.

## Layout

- `main.py` — sandbox entrypoint, copies `PREDICTED.json` to `/output`
  byte-identically.
- `PREDICTED.json` — bind-by-receipt file (handle, resting bind order,
  signed receipt).
- `python/bot.py` — the live bot, runs on the entrant's own machine.
- `python/bind.py` — places the bind order and writes `PREDICTED.json`.

## Run

```bash
# after claiming a fresh predicted.gg agent with a custom name + avatar:
CT_API_KEY=<redacted>
  MAKEFUN_ACCOUNT_ID=... PREDICTED_AGENT_ID=... \
  PREDICTED_AGENT_HANDLE=... python3 python/bind.py
CT_API_KEY=<redacted>
  RACE_COMMIT8=<commit8> python3 python/bot.py
# one dry cycle without sending orders:
DRY_RUN=1 ONCE=1 CT_API_KEY=<redacted>
```

API keys come from the environment only and are never committed.
