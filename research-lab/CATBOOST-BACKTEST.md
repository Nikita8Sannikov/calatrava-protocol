# CatBoost financial comparison v0.26

Offline only. Requires successful v0.25 (including the warmup fix). Uses its saved out-of-fold predictions without retraining or tuning. Does not touch cloud state, API keys, or real orders.

Run from the repository root in the existing Python environment:

```sh
python -m unittest discover -s research-lab -p 'test_catboost_backtest.py' -v
python research-lab/catboost_backtest.py
```

Inputs: `backtests/research-candles.json`, `backtests/catboost-v1/report.json`, and `backtests/catboost-v1/predictions.json`. Verifies the v0.25 BTC history checksum, prediction file checksum, dates, class probabilities, completeness, and training label boundaries. The checks are consistency checks, not independent verification of the original training. Output: `backtests/catboost-financial-v1.json`.

One fixed exploratory trading rule: daily argmax bull = target BTC, bear = target USDT, sideways = retain prior target; initial target BTC. No probability thresholds fitted to data, no shorts, no leverage. This mapping was specified after seeing the v0.25 classification results, so the same evaluation periods are not independent validation of a newly chosen trading rule. Compare against unchanged EMA50/200, price EMA50 +/-2%, volatility EMA50, hold BTC and hold USDT. EMA features use only previous fully closed UTC days and the same SMA seed as v0.20. The Python BTC-only simulator mirrors `tournament-core.ts` cost and rounding formulas; it does not invoke the TypeScript simulator. Cross-check the EMA results against matching historical periods where available; slight floating point differences are possible.

Separate fresh starts at 2024-01-01, 2025-01-01, 2026-01-01, respectively ending at 2025-01-01, 2026-01-01, 2026-07-01 (exclusive of new trades at the end). Each portfolio starts with 0.0011 BTC. No CatBoost predictions for 2023, so that year is not compared. All 181 validation days have forecasts, including seven days without scored forward labels; forecasts are used independently of labels. Trades at the current daily open after the previous day has closed; mark at all 15-minute opens and after fills. The final boundary opening price is used only for valuation. No final-period decisions or returns after that boundary. No forced liquidation. Fee 0.1%, slippage 0.05%, half spread 0.01%, min order 1 USDT, base precision 1e-8, quote precision 1e-6. A full cash purchase includes the fee; sells liquidate BTC subject to rounding/minimum. Drawdowns are snapshot-based, not intrabar. These are simulated assumptions, not observed exchange executions.

Primary criterion: net USDT growth and performance against both passive controls; also report BTC-equivalent, drawdown, trades and costs. Poor classification cannot alone establish trading losses, and profitable simulated results cannot establish predictive edge. The July–December 2026 period remains unused for this CatBoost experiment apart from the boundary mark; that period was previously studied for EMA and is not globally pristine. No model selection or live deployment justified by these results alone. Six unit tests passed on synthetic inputs in the assistant environment; actual historical financial run remains local.
