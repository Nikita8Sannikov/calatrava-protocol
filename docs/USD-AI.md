# v0.39 — USD-first AI (prospective paper experiment)

The original LLM groups retain their original prompts, portfolios and history. This new independent experiment tests the objective mismatch identified in the release audit, and whether deterministic risk limits help. No real exchange orders or trade credentials are used. It is not an optimized or proven profitable system.

## Matched experiment

Every arm begins at the same public Kraken BTC/USDT snapshot with its own 0.0011 virtual BTC. BTC, ETH and SOL spot markets only. Groq `openai/gpt-oss-120b`, identical compact market inputs (existing 32-closed-candle indicators, latest eight candles, bid/ask, balances, previous action), no news. One model decision per active arm per six-hour UTC slot; one order at most per portfolio per slot. The original-objective arm is a new matched BTC-objective control, **not** the existing hourly Baseline or Hedge cohort. No changes to prior AI experiments.

| Arm | Objective | Risk rules |
|---|---|---|
| btcObjective | BTC-equivalent after costs | Original $10 buy budget, whole-position sells |
| usdObjective | USDT after costs | Identical budget and execution |
| usdRisk | USDT after costs | Deterministic capped buys and stop exit |
| holdBTC | Passive control | Keep starting BTC |
| holdUSDT | Passive control | Sell starting BTC once, then hold |

All fills are virtual, at the saved snapshot's bid/ask with 0.1% modeled fee and 0.05% slippage. This is a common reference snapshot captured before model inference, not a verified later executable quote; it omits the market movement during inference. No historical fills are inserted for missed rounds. Equity is marked using the snapshot's last price, drawdown is sampled, not intrabar. Minimums and precision use the existing Kraken adapter. Each cohort has a fixed 30-day duration measured from its own first snapshot. No forced sale on expiry. Compare USDT net return and maximum drawdown against both matched controls, not absolute values across older groups. A 30-day result is preliminary, not proof of a robust edge.

## Risk rules (predeclared, not optimized)

Risk arm buys spend at most the lesser of $10, 20% of equity, cash available after retaining a 20% cash reserve, and the amount that keeps the purchased asset at or below 50% of post-fill marked equity. The budget formula accounts for modeled fees, slippage and mark-vs-ask differences. The 50% cap is a **new-buy limit**, not a forced initial reduction or guaranteed continuous exposure limit: the identical initial portfolio is 100% BTC, and price movements can move allocations above the cap. The same applies to the cash reserve. The risk arm checks the latest completed 15-minute close at each six-hour observation against its initial mark or weighted entry execution price; a fall of 5% triggers a full-position sale at the snapshot's bid less slippage. Pending exits are retried at future observations if below the executable minimum; exits take precedence over discretionary decisions. Only one such order per slot; multiple pending symbols use fixed BTC/ETH/SOL ordering. No same-slot reentry. Stops do not guarantee a loss ceiling and can miss a fall that recovers between observations. These rules are an experimental overlay, not a claim that a 5% stop is best.

## API usage and integrity

The runner reads the original `state.json` in the supplied directory and refuses to spend API quota until the latest actual deadline of main, Hedge, Competitive and Hybrid. Missing/uninitialized old groups cannot start after main expiry under the existing lifecycle rules. It rejects absent/invalid legacy state; the legacy file must be authentic, current and read-only for this runner. The existing legacy tournament is not modified. No API key or raw error body is persisted. Same model for all arms; rotating role order; no retries; up to three request attempts per slot, four slots per UTC day (up to 12 attempts per day for successfully persisted runs). 500 completion-token budget and 12,000-byte request-body ceiling per call. These are local bounds, **not** a reservation of provider quota or a hard token-per-day guarantee. External requests, killed runs or failure to persist a run can still consume quota. On any model failure, all discretionary arms skip that slot; deterministic protective sales can still proceed and are labeled in the audit. The model never controls order sizes or minimums.

Separate file `usd-ai.json`, atomic writes, frozen configuration hash, no writes to `state.json` or `finalists.json`. The cloud workflow must serialize writers with the existing `calatrava-tournament` concurrency group. Do not launch overlapping local and cloud copies using the same state. A local lock prevents concurrent writers in one directory. Repeated saved slots do not request the model again. Configuration changes require a new independent experiment, not resetting state.

## Validate now (no API requests)

```sh
node --check src/usd-ai.mjs
node --test tests/usd-ai.test.mjs
npm run typecheck
```

The 12 isolated Node tests use synthetic closed candles, simulated model answers and mocked HTTP. They cover deadline gate, matched prompts, strict decision schema, costs/minimums, post-fill risk limits, pending exits, failure pairing, independent controls, rotation, persisted quota/cadence, no duplicate trades, and state isolation. Actual Kraken and Groq calls from this runner are not verified in the local test. Production CLI reuses `src/kraken.ts` and `src/indicators.ts` through existing `tsx` dependency. No new dependencies.

## Integration boundary

This version supplies the engine and tests only. It does **not** add a scheduler or dashboard yet. v0.40 will wire the existing engine to a gated cloud workflow and display its separate state; no new strategy families. The eventual production command is `node --import tsx src/usd-ai.mjs --state-dir=.tournament-state` using the real state checkout and the existing Groq secret, only after the old AI experiments finish. Do not run it on your personal demo or real exchange portfolio. Before activation verify actual workflow, legacy gate, unchanged earlier state, and subsequent scheduled slots. No historical profit figures are claimed for USD-first AI.
