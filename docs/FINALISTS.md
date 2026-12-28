# v0.37 — Finalists Arena (prospective paper only)

## What runs

A separate BTC/USDT spot paper tournament, using Kraken public market data and no credentials or order APIs. Four original EMA families, four frozen v0.34 winners (1000 trials per family), four stop/sizing variants and two passive controls, exactly the 14 configurations compared in v0.36. Parameters are explicit constants in `src/finalists-live.mjs` and are hash-locked in persisted state. No online optimization, no change to earlier cohorts or their settings. No real funds.

| Family | Optimized fixed parameters |
|---|---|
| Cross | EMA40/160; TP50%; volatility target 2%; cap 100% |
| Band | EMA95; band 3.5%; TP50%; volatility target 3%; cap 100% |
| Volatility | EMA100; band max(2%, 20-day std); TP50%; full allocation |
| Adaptive | 90% Cross EMA10/290 + 10% EMA10 Band 5%; no rebalancing between sleeves |

Original EMA parameters are 50/200, band 2%, volatility floor 1%; original Adaptive splits 50/50. Stop variants use 5% stop and optionally a daily volatility target of 2%. Each portfolio starts with its own 0.0011 virtual BTC, including both controls. The USDT control pays initial conversion costs. Adaptive sleeves share only their own initial budget, not cash transfers. No real positions or Bybit account involved.

## Execution and limitations

* First observed snapshot initializes all participants at one common price. Daily signals use closed UTC daily candles, seeded with SMA and updated as EMA. The saved daily history is append-only and verified against overlapping source candles. Kraken provides a rolling warmup, not the exact historical Binance/Bybit seed.
* Target cadence is 15 minutes. Risk overlays inspect the latest completed 15-minute candle; simulation fills at the **observed** bid/ask with 0.1% modeled fee and 0.05% slippage, rounded according to Kraken public pair rules and minimums. Historical v0.34/v0.36 tests used next-bar opens and constant modeled spread. The prospective engine is therefore a distinct execution experiment, not an exact reproduction of the historical return series.
* If risk exit executes while the EMA remains bullish, reentry waits for bear then bull. Unfilled exits remain pending. Volatility sizing and allocation adjustments occur on daily decisions with a 10 percentage-point deadband for interior weights. No automatic rebalance between Adaptive sleeves. Initial BTC held in each portfolio is treated as entered at its initial mark, as in the backtest.
* A missed slot is counted when the next snapshot succeeds; no invented fills, no retroactive trading. Risk triggers during missing data can be missed. Drawdown is sampled, not intrabar. A failed data request leaves the last saved state unchanged. GitHub Actions logs expose failed runs; the dashboard indicates old timestamps. Stop losses do not guarantee a particular loss ceiling.
* Separate `finalists.json` stored on `tournament-data`; existing `state.json` never written by this workflow. Both use the same GitHub concurrency group to serialize branch writers. GitHub may delay/drop scheduled runs (and replace pending runs in a concurrency group); observed gaps are therefore important. Nominal schedule is minutes 7,22,37,52 UTC (up to 96 workflow attempts/day), manual dispatch is also available. Repo is public at the time of audit; verify Actions availability/usage if settings change. There are no Groq/Tavily requests or new package dependencies.
* Expiration: 365 days from first actual snapshot; no terminal forced sale. The scheduler itself must be disabled after the experiment if no longer needed; expired steps return without requesting market data. Review at 30/90 days (not a promise of statistical sufficiency). The current objective is net USDT growth versus both controls with acceptable risk, not BTC accumulation alone. A positive result on a few trades is insufficient evidence of robust advantage. No automatic real-money selection.

## Install and validate

From the repo root:

```bash
node --check src/finalists-live.mjs
node --check docs/finalists-arena.js
node --test tests/finalists-live.test.mjs
npm run typecheck
```

After push, open Actions → **Calatrava Finalists** → Run workflow (main). Scheduled runs also become eligible on main if Actions scheduling is enabled. Verify a new `tournament-data/finalists.json` appears with 14 participants, one shared starting timestamp, and history that advances across distinct slots. The old `state.json` must remain intact (it may independently advance through its existing tournament). Verify Finalists Arena on the Pages dashboard. Repeat manual dispatch in the same slot should not add a trade or a snapshot. If you want a local public-data smoke test, use a separate directory, never the Git checkout of the state branch:

```bash
node src/finalists-live.mjs --state-dir=data/finalists-smoke
```

Local smoke start is not the cloud start. Do not copy the local state into the cloud.

## Tests / remaining acceptance

10 Node tests cover frozen configs, independent allocations, SMA/volatility, immutable history, closed-bar stop and take, pending order, minimums, gaps, expiry, parsing, atomic persistence and no legacy-state writes. The final regression compares all 14 portfolios over 384 synthetic 15-minute bars to values generated by the unchanged v0.34 Python engine with matched prices, 0.01% half spread, fee/slippage, fixed minimums and precision. Six fields per participant (equity, drawdown, buys, sells, fees and risk exits) agree to 1e-8. Synthetic terminal mark equals the last sampled price. This is a regression, not proof of live profitability.

Real Kraken calls from the new runner, actual Actions execution and browser rendering still require acceptance after push. Existing full TypeScript compilation is not part of the new isolated JS tests. No private API keys are required. No state/market data files or generated outputs should be committed to main.
