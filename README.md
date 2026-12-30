# Celdora index archive

The daily record behind the Celdora indexes. Rules: [celdora.finance/methodology](https://celdora.finance/methodology).

Every day after the 00:00 UTC close, an automated job reads the Chainlink price feeds on Ethereum named in section 4 of the methodology, saves the last update at or before the close, and recalculates both indexes from the saved prices.

| File | What it holds |
|---|---|
| `data/prices.csv` | Each feed's price at the close, when that price was posted, and its Chainlink round number |
| `data/steady.csv` | Celdora Steady: index level, weights, and any reset or trim |
| `data/growth.csv` | Celdora Growth: the same |
| `data/checks.csv` | The section 5 comparisons (token against what it tracks), for information |
| `resets/` | For each yearly reset of Celdora's two public wallets: the plan, every order, and the result |

Both indexes start at 100 at the 00:00 UTC close on December 5, 2026.

## Check it yourself

- Every price can be read from the feed contract on Ethereum using the round number in `prices.csv`.
- A price is written only when two independent public Ethereum endpoints return the same round and value.
- `python3 scripts/archive.py --offline` recalculates the indexes from `prices.csv` with no network access. Python 3 only, no packages.
- The file history on GitHub shows when each day was recorded.

## How the index is calculated

Between resets the weights drift with prices: index today = index yesterday × the sum of (weight yesterday × price today ÷ price yesterday). On a yearly reset (the January 1 close) or a trim (the close after Bitcoin's share ends a day above the trim level), weights return to target and 0.30% of the value traded is deducted. Value traded is counted once per swap: half the sum of the absolute weight changes.

Token-failure actions under section 5 are decided and published by Celdora; `checks.csv` only reports the comparisons.

Research and education only, not investment advice. Celdora has no token.
