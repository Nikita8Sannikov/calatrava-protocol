# Strategy evaluation · v0.30

Read-only extension to Calatrava Arena, loaded after the existing cohort renderers. No changes to the execution engine, scheduler, state schema, API use, historical candles, or trading parameters. Evaluations refresh when the existing dashboard renders a new state or a locally opened JSON file.

## Method

- Evaluate each of the seven cohorts separately, from its own start capital to its last saved snapshot. Never compare raw balances or rank returns across cohorts with different start/end dates.
- USD-denominated return is `100 * (equity / initialUSDT - 1)`. USDT is the simulation's dollar-denominated unit; this does not assume an exact USD exchange rate in real markets.
- Excess returns are arithmetic differences in percentage points against that cohort's Hold BTC and Hold USDT. For the original cohort the equivalent keys are `buyAndHold` and `cash`.
- A strategy is marked as positive and above both controls only when its net return is positive and both excess returns are positive (tolerance 0.000001 percentage points). Otherwise it either has no positive return or does not exceed both controls. This is a descriptive snapshot, not a selection criterion sufficient for deployment.
- Equity already incorporates executed trading costs. Fees are displayed separately and never subtracted again. Drawdown is the stored maximum over observed snapshots. Trades count executed buys and sells. Zero trades are explicitly indicated.
- Use each cohort's own latest timestamp even after its experiment ends. Missing cohorts remain pending; incomplete statistics do not produce a winner.
- Adaptive stores its latest statistics separately from its compact equity history. All other cohorts expose statistics on the last history item.
- The display warns when fewer than 30 elapsed days have been observed. This is a descriptive warning, not a statistical confidence threshold. Longer periods, too, can be inadequate, especially for rare-trading EMA strategies. No claims of statistical significance or profitability in future markets.

## Verification

```sh
node --check docs/performance-arena.js
node --test tests/performance-arena.test.mjs
python3 -m http.server 8080 --directory docs
```

Open http://localhost:8080 and inspect the Efficiency Review section (or load a local saved state.json). No backend build or new dependencies. Unit tests cover matched controls, costs, missing data, own dates, Adaptive schema and renderer wrapper with a mocked DOM. A live browser visual check is still required. No real orders are authorized.
