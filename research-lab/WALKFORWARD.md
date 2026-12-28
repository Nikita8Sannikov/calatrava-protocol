# EMA walk-forward — v0.35

Research only. No cloud state, API credentials, order placement or existing strategies are modified.
Requires v0.34 and its earlier research-lab dependencies. Reuses `optimize_ema.py` as-is.

## Motivation and prior observations

The v0.34 searches with 50, 250 and 1000 trials per family used the same development years (2024–2025), with later evaluation on the already researched year 2026. The best development objective increases with search budget, but a larger search is not necessarily more predictive. In particular, the 250- and 1000-trial-per-family runs both returned 7.44% for the optimized band on the last half of 2026, and 9.20% for volatility. Continuous 2024–2026 returns are descriptive, since they include the training period.

## Protocol

- BTCUSDT 15-minute candles, existing version-1 dataset `backtests/research-candles.json`.
- Expanding selection history from 2024-01-01; prior candles are used only to warm up the indicators. Selection slices are half-years, not the full years used in v0.34. The last training slice is shortened by one UTC day to leave a full day between its terminal valuation open and the test's first tradable open.
- Four test windows, end exclusive for trading (end open used only for final valuation):

| Fold | Selection cutoff (terminal open) | Test start | Test end |
|---|---|---|---|
| 2025-H1 | 2024-12-31 | 2025-01-01 | 2025-07-01 |
| 2025-H2 | 2025-06-30 | 2025-07-01 | 2026-01-01 |
| 2026-H1 | 2025-12-31 | 2026-01-01 | 2026-07-01 |
| 2026-H2 | 2026-06-30 | 2026-07-01 | 2026-12-24 |

- For each fold, create a fresh seeded TPE study for each of `cross`, `band`, `volatility`, `adaptive`. Search space, initial candidate trials, execution and transaction cost model match v0.34. Selection objective: mean log net equity ratio across all training half-years and both cost scenarios, minus 0.5 times the worst drawdown fraction across those runs. Equal slice weight, despite the final slice being one day shorter. Seed = CLI seed + 100 × zero-based fold index + family index. No future test returns are supplied to a study.
- Before reading the later test candle prefix, atomically write `frozen.json` with the winning parameters, training metrics and data hash. Recheck training hashes and previously evaluated prefixes for data changes.
- Evaluate both the frozen winner and the original default for each family, plus Hold BTC and Hold USDT, in each fold with base and combined stress costs. No selection based on test results within the program.
- Each independent test starts with 0.0011 BTC, initial USDT at the first test open, zero cash, reset signal hysteresis/exit state and fresh position(s). Passive cash pays conversion costs. All folds use the same starting convention. They are not a single sequential portfolio; a switch in parameters or adaptive split is not a free rebalance of an existing account. Do not use the index as a live equity curve.
- `reset_fold_growth_index_pct` is the product of independent net return ratios minus one, in percent. Also report mean/worst fold return, worst **individual fold** drawdown, count of positive folds, count with strictly positive growth and both controls beaten, count beating the corresponding default, and number of simulated fills. None of these is a continuous portfolio drawdown. Dollar minimums and starting capital differ as BTC price varies, so scaled hypothetical returns are not exact compounded dollars.

## Run

From project root with the v0.34 Python environment:

```bash
python -m unittest discover -s research-lab -p 'test_walkforward_ema.py' -v
python research-lab/walkforward_ema.py --trials 100
```

100 trials × 4 families × 4 folds = 1600 trials. Optional 250 per family/fold = 4000 trials:

```bash
python research-lab/walkforward_ema.py --trials 250 --out backtests/ema-walkforward-4000
```

Selection reruns 2–5 historical half-year slices under two cost scenarios per trial; this is more work per trial than some previous experiments. Runs are local and sequential. An existing output directory is deliberately refused to prevent overwriting results. No resume support. Interrupted runs retain completed fold reports and trial logs.

Outputs: `manifest.json`, one subdirectory per fold (`trials.jsonl`, `frozen.json`, `report.json`), and final `report.json` with summaries for both cost scenarios. Terminal shows the per-fold figures and final comparison. Inspect frozen configurations across folds, not just the highest return. An apparent improvement on one fold is weak evidence; repeated underperformance versus the original or passive controls is a reason for caution. Do not tune on the test results and then call them untouched validation.

## Limitations

All these historical dates have already been inspected in previous project iterations. The fold-level chronological separation is useful against direct temporal leakage, but there is no globally pristine holdout, no estimate of statistical significance, and no guarantee of profitability. The selected historical families/space and score have research-selection bias. A parameter choice that works only at one boundary or under one cost model is not robust. Later steps should test the cross-exchange assumptions and prospective paper execution without changing the current cohorts. Real funds remain disconnected.

Checks in the isolated research copy: six new tests, 53 financial-simulation tests in total, and 48 actual Optuna trials (3 × 4 × 4) on synthetic candles spanning December 2022 to December 2026. Actual historical candles and cloud execution were not available in this environment.
