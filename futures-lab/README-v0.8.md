# Futures v0.8 — shared-wallet portfolio experiment

Offline only. Reuses the three validated v0.7 history files, no downloads or API orders. Run from the repository root:

```sh
python -m unittest discover -s futures-lab -p 'test_*.py' -v
python futures-lab/portfolio_engine.py
```

## Design

One virtual USDT wallet of $50 or $500, not $50 per symbol. Positions have separate isolated margins, shared free cash, same fees/slippage/funding mechanics as v0.7. Each asset's snapshot quantity step/minimum and base/stress costs are retained. Funding uses shared free cash first then its isolated margin; no cross-margin rescue. Liquidation loses only the affected isolated margin. All calculations are simulated. Existing v0.1–v0.7 and Spot code unchanged.

Five baskets: BTC, ETH, SOL, ETH+SOL, BTC+ETH+SOL. Single-market controls use equal allocation; the two multi-market baskets compare equal weights with inverse-volatility weights plus positive-correlation shrinkage. 35 aligned daily returns strictly before the decision. Weights sum to one; risk scale = sqrt(sum squared risk contributions / covariance-adjusted risk with negative correlations clipped to zero), capped at one. This heuristic offers no hedging credit and does not estimate optimal allocations. A single-market portfolio has weight and scale one.

14 configurations per basket/allocation: daily cross50_200 and Carver ensemble (v0.5 target), long-flat or long-short, control or drawdown; Turtle S1 filtered, S1 unfiltered and S2 long-short, 2% equity-per-N risk, max 1 or 4 units. This subset is chosen after v0.7, including the ETH hypotheses; not preregistered independent evidence. Turtle risk is scaled by allocation and correlation factor, campaign N and unit size frozen on entry, no forced minimum or up-round. Daily isolated leverage 2; Turtle 5. Target per-asset gross cap 2 times allocated equity, total target gross cap 2 times equity; actual exposure can drift. Daily targets computed from common pre-trade equity, reductions before adds; fixed symbol priority BTC, ETH, SOL. Cash may remain idle. Daily adds are buffered by 10% of target units; reductions are not. No allocation transfer from isolated margin except through reductions. Turtle uses v0.4 breakout/filter/stop functions and symbol-specific tick, but joint execution and sizing are new and not exact single-market replay. Opening gaps handled before intrabar extremes. Within a 15m bar, existing mark liquidation and stops processed before possible entry/add; do not reuse intrabar release of cash or gross budget until next bar. Fixed deterministic symbol priority, not a reconstruction of simultaneous fills. Mark adverse extrema prioritized on unknown intrabar path. Drawdown uses an adverse simultaneous-price envelope in addition to observed open/close valuations: conservative synthetic drawdown estimate, not true realized joint path, and may exceed actual stop-limited loss. No cross-asset intrabar timeline is known. Caps use estimated opening prices and execution price of current leg, not guarantees at all prices.

Five periods, two capital levels and two cost cases, 7 basket/allocation combinations × 14 × 5 × 2 × 2 = 1,960 runs. All historical data already used for research; no true holdout. Snapshot exchange rules are not historically verified. Price-hold proxy uses fixed equal initial quantities in notional-weight terms with no fees/funding; it is not an executable perpetual benchmark. Cash = 1.0. Statistical screening is deliberately deferred to v0.9. No prospective or real approvals.

Outputs `backtests/futures-portfolio-v08.json` (full daily curves, controls, hashes, per-asset metrics); `backtests/futures-portfolio-v08.summary.json` (compact matched metrics for all periods); partial checkpoint separately marked incomplete and removed on success. Send terminal + summary, keep full report for v0.9. No resume from partial; rerun if interrupted.

Tests use mocked/synthetic data; actual historical dataset is not included in this archive.
