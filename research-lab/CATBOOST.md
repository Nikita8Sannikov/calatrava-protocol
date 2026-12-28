# CatBoost regime research v0.25

Offline research only, separate from the cloud tournament. No exchange, LLM or other API calls, no changes to state.json, no trading orders. Requires Python 3.10+ and the existing BTC history export `backtests/research-candles.json` (version 1). Use the existing Python environment.

```sh
python -m pip install -r research-lab/requirements-catboost.txt
python -m unittest discover -s research-lab -p 'test_catboost_regime.py' -v
python research-lab/catboost_regime.py
```

## Frozen hypothesis

At each UTC midnight, estimate the probability of BTC's next seven-day open-to-open return being below -2% (bear), above +2% (bull), or in between (sideways). This is a forward return classification, not a claim that intraperiod price movement is small or that a structural market regime has been identified. The horizon and threshold are initial research choices, not optimized parameters.

Aggregate BTCUSDT 15-minute candles into complete UTC days; reject gaps, duplicates and invalid OHLCV. Ignore all candles on/after 2026-07-01 for this experiment. Use only preceding completed days for features; shift every feature by one day. Features: 1/3/7/14/30/90-day close returns, 7/20/60-day population volatility of daily returns, relative distance to SMA-seeded daily EMA20/50/200 and EMA gaps, distance from 30/90-day rolling close highs, daily high-low range normalized by close (current and trailing seven-day mean), volume relative to its trailing 20-day mean. Require 200 complete UTC days before the first eligible decision. If fewer than 200 days precede Jan 2023, exclude only the structurally unavailable initial training days; use the same actual training start across folds. Evaluation dates are unchanged. Invalid features after warmup still stop the run with the exact day and feature names.

The classifier is fixed: CatBoost multiclass, 300 trees/iterations, depth 4, learning rate 0.03, random seed 42, two CPU threads. No hyperparameter search, no random time split, no validation-based early stopping. Feature values are not standardized, imputed or fitted on the evaluation data. Label thresholds refer to gross BTC price movement, not trading profit.

## Chronology

| Fold | Train (starting Jan 2023) | Predict (end exclusive) |
|---|---|---|
| Development 2024 | before Jan 2024 | Jan 2024 – Jan 2025 |
| Development 2025 | before Jan 2025 | Jan 2025 – Jan 2026 |
| Validation | before Jan 2026 | Jan 2026 – Jul 2026 |

Each training label must finish strictly before its fold's prediction start. Similarly, metrics include only labels finishing before that evaluation period ends. The final seven days of each prediction period have predictions but null evaluation labels in the export. With sufficient pre-2023 warmup the final model has 1089 training days, 181 validation predictions and 174 labelled validation days. A shorter warmup reduces only the training count, and the actual start and omitted days are recorded in report.json. The 2024/2025 predictions are from separately fitted expanding-window models; they are not predictions by the saved final model. No predictions are made for 2023, which is initial training only.

Daily seven-day targets overlap. Scores are descriptive, not independent observations or statistical proof of an edge. The simple comparison predicts fixed class probabilities from the training distribution (majority class for hard predictions). Report accuracy, balanced accuracy (mean recall of represented classes), macro F1 (all three classes), log loss, confusion matrix (rows actual, columns predicted; bear/sideways/bull), class counts and predicted counts. No trading simulation in v0.25; better classification need not yield greater net dollar capital.

## Outputs (local only)

`backtests/catboost-v1/` contains:
- `report.json`: model configuration, input hash for pre-final BTC data, library versions, scores and output hashes.
- `predictions.json`: dated out-of-sample class probabilities; label and forward return are evaluation-only fields, never trading inputs.
- `model.cbm`: final development-trained model; January–June 2026 validation is not used in fitting it.

Keep these local under gitignored `backtests/`. Do not overwrite the report after seeing the final-period results; treat changes as a new experimental version. July–December 2026 remains excluded here, although it has already been used by earlier EMA research and is not a globally pristine holdout. Prospective data will still be needed.

## Next stage

v0.26: freeze a trading mapping from model probabilities to BTC/USDT allocation, then use the same execution simulator and common dates as the EMA/passive controls; compare net USDT growth, drawdown, fees and trade count. Do not count prediction accuracy as investment return. If the model does not add useful evidence, do not promote it merely because it is ML. No real-fund deployment.

## Verification

Seven tests passed with Python 3.13, CatBoost 1.2.8, NumPy 2.3.5, pandas 2.2.3, scikit-learn 1.8.0. A separate synthetic end-to-end run completed all three folds and verified the saved model can be reloaded and the prediction counts/hashes are consistent. No actual historical data was available in the assistant runtime; run the commands above on the local data for real results. No changes to existing TS or cloud files.

## Warmup fix

The initial local run passed 7 tests but failed before training because a training-period feature was non-finite. The fix handles insufficient initial EMA200 warmup without dropping invalid interior rows. The precise cause in the local history has not been independently verified. Parameters, labels, features, prediction dates and the excluded final period are unchanged.
