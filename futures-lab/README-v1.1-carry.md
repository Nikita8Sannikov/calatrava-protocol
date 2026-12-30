# v1.1 — carry sensitivity and margin-exit diagnostics

Additive, research only. v1.0 and registered Shadow files are unchanged. No exchange orders, API keys, borrowing, capital transfers or approval. v1.0's original screen remains failed. These new conditions are chosen after inspecting v1.0 and are exploratory, not an independent test or a relaxed admission rule.

## Observed v1.0 result

480 runs, 48 configurations. Continuous: 39 active in both cases, all 39 positive in base, 0 positive in stress; 9 active without liquidation in either case. 23 of 39 active stress paths received negative net funding. BTC $50 cannot open any matched position. All 16 SOL configurations (both capitals) suffer liquidation on continuous history. Best stress return among active nonliquidated $50 pairs: ETH carry5pct30d, fraction 0.9, $51.80 base / $48.27 stress. The original adverse funding surcharge is 0.0002 per settlement, equivalent to 21.9% of constant notional per year if settled exactly every eight hours; actual timing, notional and holding duration vary. This is a severe hypothetical carry shock, not an observed exchange fee.

## Run

```sh
python -m unittest discover -s futures-lab -p 'test_*.py' -v
python futures-lab/carry_sensitivity.py
```

Uses the exact frozen v1.0 spot/perpetual inputs and existing `backtests/futures-neutral-v10.summary.json`. Verifies hashes and replays all 96 continuous v1.0 base/stress observations against all recorded aggregate fields. Fails before publishing on mismatch. No downloads. Writes `backtests/futures-carry-sensitivity-v11.json` (daily equity and all runs) and `backtests/futures-carry-sensitivity-v11.summary.json`.

Fixed 48 configurations × 5 periods × 5 scenarios × 2 risk policies = 2400 runs, including 480 original-case original-policy reruns. Same entry signals from actually settled historical funding, same spot and futures sizing and isolated 1x. The five scenarios use base friction and actual funding, or stress fees/slippage/maintenance margin and actual funding less 0, 0.5, 1 or 2 basis points per settlement. The 2bp stress is unchanged. Separate reported actual funding on the path and synthetic funding debit; quantity/holding duration can differ between scenarios, so differences are not a pure fixed-position attribution. High-cost cases change margin assumptions too, not just fees. Original risk policy unchanged. Alternative closes both legs when remaining short isolated equity minus maintenance and exit-fee requirement is <=25% of mark notional, measured at the 15-minute opening price, after open liquidation and funding checks. No early exit at future intrabar extremes. Cannot rescue a gap across liquidation. Skip remainder of UTC day plus next full UTC day before re-entry; real liquidation still permanently locks. Fixed 25% threshold and cooldown are design choices, not optimized. Retains v1.0 pessimistic opposing extrema and approximate liquidation and cost model; simultaneous executable quotes, legging, fees in base asset, actual historical exchange rules, collateral transfers, market impact and outages are not reconstructed. All results historical only; approved list remains empty. No new statistical selection. Next research (not included): relative-value/statistical arbitrage and dated-futures basis.

## Shadow

Preserve the entire `backtests/futures-shadow-v10/` directory including state, caches and immutable extensions. No changes to frozen source files. Registration in supplied terminal log: 2026-12-31 00:00 UTC. First complete research day available after 2027-01-01 00:16 UTC (01:16 Serbia). Repeat `python futures-lab/shadow_arena.py` after that boundary. This is delayed closed-bar replay, not actual live or demo fills. No scheduler installed.
