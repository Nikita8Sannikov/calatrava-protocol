# EMA exit overlays — v0.31

Offline research. No orders, API calls, model training, changes to cloud state or edits to existing algorithms. Reuses the v0.25-fix through v0.28 Python research modules and the exported `backtests/research-candles.json`. Run from the repository root in the existing Python environment.

```sh
python -m unittest discover -s research-lab -p 'test_exit_backtest.py' -v
python research-lab/exit_backtest.py
```

## Frozen hypotheses

For each of EMA50/200, EMA50Band, VolatilityEMA50, compare its unchanged version with three independently tested overlays:

- `stop5`: sell BTC after a fully closed 15-minute candle closes at or below 95% of the position's entry reference price.
- `take10`: sell at or above 110% of that reference price.
- `trail7`: sell at or below 93% of the highest observed closed 15-minute price since entry (including the entry reference).

The entry reference is the market open used by the simulator at the initial allocation or successful buy, NOT the cost-inclusive fill price. The thresholds refer to price movement, not net portfolio return. The initial BTC is already owned; use the start-of-period open as its reference, with no initial buy fee. The previous candle close is evaluated only after entry; the pre-start close never triggers an exit. Execute a triggered sale at the next open with the same synthetic spread, slippage, fees, and rounding as v0.28. No intrabar high/low triggers and no guaranteed stop price: gaps and execution costs can cause losses larger than 5% or 7%. Take profit does not guarantee a 10% realized net return.

Risk exits take priority over daily EMA decisions. A failed exit due to the minimum order remains pending and is retried on later opens. A successful exit locks buying while the daily EMA target remains BTC. A daily cash target resets the lock; a subsequent BTC target permits re-entry. No same-open re-entry. An ordinary EMA sale resets the entry reference. Only one overlay is active per candidate, not all three. The re-entry rule is part of the hypothesis and may miss rebounds or long trends; results do not isolate the threshold from this rule. Thresholds and re-entry policy were chosen before running the new experiment, not optimized.

## Comparisons

15 strategies total: 9 overlay variants, 3 unchanged EMA controls, unchanged Adaptive 50/50, Hold BTC, Hold USDT. 0.0011 BTC per strategy; independent period starts, except the continuous period. Five date ranges from v0.28: calendar 2024, calendar 2025, Jan–Jun 2026, Jul–Dec 23 2026, continuous Jan 2024–Dec 23 2026. End date is exclusive; the terminal open is a mark only. All prior periods were already inspected and are not an independent holdout. This research is exploratory, not evidence of future profits.

Two cost scenarios: v0.28 base and combined stress (fee 0.1% / 0.2%, slippage 0.05% / 0.1%, half-spread 0.01% / 0.05%, minimum order 1 / 5 USDT). 150 strategy-period-cost evaluations. Drawdown is marked on 15-minute opens and after fills; intrabar loss can be worse. No leverage, no shorting, no forced exit. All assumptions remain synthetic, not exchange execution guarantees. The Adaptive control is unchanged; no exit overlay is applied to it in this experiment.

The console prints capital, net USDT return, max drawdown, trades, successful risk exits, difference in percentage points versus the corresponding unchanged EMA, and stressed return. The JSON report includes the full stats, input digest, risk signals, skipped risk exits, and final lock/pending flags. The file is written atomically to `backtests/ema-exits-v1.json`. Review the number of executions and whether reducing drawdown sacrificed return; do not select the historical winner automatically. The final-period history has already been used for research; any candidate needs prospective validation.

## Verification

Seven new tests passed in a reconstructed local environment using v0.25-fix–v0.28 modules. Tests cover closed-candle timing, re-entry lock, trailing reference, failed exits, normal EMA reset, unchanged controls under both cost scenarios and no terminal trade. A separate synthetic end-to-end run verified the real JSON loader, indicators, both cost scenarios and report writing using 220 days of generated data and one three-day evaluation. Actual historical data and the full 150 evaluations have not been run in the assistant environment. No GitHub changes or cloud runs were made.
