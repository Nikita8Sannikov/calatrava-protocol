# EMA position sizing — v0.32

Offline research only. No changes to cloud state, strategies, or credentials. The primary objective is net USDT equity growth. Run from the repository root with the existing Python environment and v0.25–v0.28 research modules installed:

```sh
python -m unittest discover -s research-lab -p 'test_sizing_backtest.py' -v
python research-lab/sizing_backtest.py
```

Input: `backtests/research-candles.json`. Output: `backtests/ema-sizing-v1.json`.

## Frozen hypotheses

Three existing daily EMA signals, unchanged: crossEMA50_200, priceEMA50Band, volatilityEMA50. Compare full BTC/cash baseline with each of:
- `fixed50`: 50% BTC when the daily signal targets BTC, zero otherwise.
- `vol2`: BTC weight = min(1, 0.02 / standard deviation of the last 20 closed daily returns) when the signal targets BTC, zero otherwise. Zero volatility uses full BTC. The target is a sizing heuristic, not a forecast or loss limit.

For intermediate target weights, rebalance only when the pre-trade weight differs by at least 10 percentage points; full exit and full allocation are not subject to that band. One partial order at the UTC midnight open, using the same closed-day features and hysteresis as v0.28. The current execution open is used for valuation and sizing, not for daily signals. Calculate quantities targeting post-cost weights, subject to rounding, available balance and minimum order. A rejected minimum order can leave the actual weight different from target. No leverage, borrowing, future candle data, or terminal liquidation. Starting capital for each portfolio is 0.0011 BTC; initial trimming pays costs. Mark at 15-minute opens and after fills; intrabar drawdown may be worse.

No stop/take/trailing overlays in this experiment: isolate the sizing effect. All six v0.28 controls are unchanged and tested for parity. Five periods (2024, 2025, 2026 H1, 2026 H2 through Dec 24 exclusive, continuous 2024–Dec 24 2026); baseline and combined stress execution assumptions from v0.28. 12 strategies × 5 periods × 2 scenarios = 120 comparisons. Historical data have already been examined, so these are exploratory results, not independent evidence. No threshold search or automatic selection for real trading.

## Verification

7 new tests and 24 existing financial simulator tests passed in a temporary local copy assembled from the previously delivered v0.25 fix and v0.26–v0.31 Python files. Real historical input was not available in the assistant runtime. Partial-order execution is a new Python implementation and not a change to the TypeScript simulator. User must run the full historical experiment locally.
