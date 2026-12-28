# Adaptive BTC exposure — v0.27

Offline only. No orders, keys, external calls, cloud state changes or model retraining.

## Frozen hypothesis

Split the original 0.0011 BTC into two independent 0.00055 BTC sleeves at the beginning of each period. The slow sleeve follows the existing daily EMA50/200 crossover; the fast sleeve follows the existing price/EMA50 with a +/-2% hysteresis band. Both use only completed UTC days. Each sleeve either holds BTC or converts to USDT. There is no transfer or rebalancing between sleeves and no leverage. Thus the initial weighting is 50/50, not a constant 50/50 allocation; the actual fraction in BTC when the signals disagree drifts with relative sleeve performance, costs, and minimum-order constraints. Each sleeve has its own 1 USDT minimum and rounding. At most one fill per sleeve per UTC day, so up to two fills overall.

This is a diversification hypothesis, not a claim of a new predictive edge. Except for rounding/minimum-order effects, the terminal equity of the combination is the average of the two component standalone terminal equities, so it cannot be expected to beat the better component in hindsight. Its possible benefit is a more stable risk/return profile across unknown future regimes. If the combination does not meaningfully improve the trade-off, retain the simpler existing candidates. The choice of components and equal initial weights is fixed for this experiment; these historical periods have already been examined and are not independent evidence of future performance.

## Reproduce

Requires v0.25 (including warmup fix) and v0.26 files already installed. Uses their existing Python simulator and candle loader, no new dependencies.

```sh
python -m unittest discover -s research-lab -p 'test_adaptive_backtest.py' -v
python research-lab/adaptive_backtest.py
```

Outputs `backtests/adaptive-two-sleeves-v1.json` (ignored by Git). Uses the same 2024, 2025 and Jan–Jun 2026 periods as v0.26; final period excluded except for the exact July 1 opening mark, on which no trade is made. Marks every 15-minute open and after each fill; no terminal liquidation. Costs: 0.1% fee, 0.05% slippage, 0.01% assumed half spread, same precision and min order as v0.26. Drawdown is calculated from combined equity, not averaged sleeve drawdowns. Compare with standalone EMA50/200, EMA50Band, VolatilityEMA50 and passive controls; standalone numbers should match v0.26. `targetSleeveDays` counts days with zero, one or two BTC target sleeves, not actual allocations. Actual exposure is reported separately.

## Verification and limits

Six synthetic tests cover accounting, disagreement, both cash, no transfers, combined drawdown, minimum order, terminal handling and standalone baseline parity. Historical local execution is pending. No parameter optimization or final-period evaluation has been performed. CatBoost v1 is not a participant in this new hypothesis; its historical evaluation in v0.26 did not demonstrate a reliable financial advantage. This research does not authorize real trading.
