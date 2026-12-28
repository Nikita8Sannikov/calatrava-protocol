# EMA risk combinations — v0.33

Offline research only. No API requests, live state changes, credentials or real orders. Reuses the v0.28–v0.32 simulators and `backtests/research-candles.json`. Run from repository root in the existing Python environment:

```sh
python -m unittest discover -s research-lab -p 'test_risk_backtest.py' -v
python research-lab/risk_backtest.py
```

Output: `backtests/ema-risk-v1.json`. It includes the input digest, fixed configuration, all period/scenario results, trading costs, exposure and daily cap diagnostics.

## Hypotheses

For each of priceEMA50Band and volatilityEMA50, compare the original signal, the existing stop5 and vol2 variants, and four new variants:

- `cap80`: target 80% BTC and 20% cash while bullish, zero BTC while bearish.
- `vol2+cap80`: target min(80%, 2% / trailing 20-day daily standard deviation) while bullish, zero BTC while bearish; zero volatility implies the cap.
- `vol2+stop5`: same volatility allocation as v0.32, plus a 5% stop.
- `vol2+stop5+cap80`: combine the preceding mechanisms.

Also retain all six v0.28 reference portfolios (including Adaptive and passive controls); total 18 portfolios per period and cost scenario, eight new variants. Five periods and two cost scenarios (base and combined stress) give 180 comparisons. All start with 0.0011 BTC independently in each period; continuous evaluation does not reset at internal boundaries. Existing 50% allocation research is in v0.32. The 80% cap tests the earlier cash reserve idea in a BTC-only system; it is not a port of every multi-asset risk-v1 constraint. No claim that 20% reserve or the other fixed thresholds are optimal.

## Execution and risk semantics

Daily EMA targets use fully closed UTC days. The 10 percentage-point allocation deadband remains, except that an allocation exceeding the cap at the daily decision bypasses it. The cap is checked after that decision, with a one-base-step rounding tolerance. It is not guaranteed intraday; market movements, minimum order size and rounding can cause exceptions. `dailyCapChecks` and `dailyCapMisses` count completed daily allocation checks and misses; pending stop execution takes priority and is recorded separately (`riskSignals`, `riskExits`, `riskSkips`, `pendingExit`). A stop exit on a daily boundary does not run a second allocation check or order on that same bar. Caps do not limit loss or guarantee a cash balance.

Stop triggers use the preceding closed 15-minute candle and execute at the next open, not necessarily at the stop threshold. The initial BTC reference is the period starting open; subsequent additions use quantity-weighted entry opens (not cost-inclusive execution prices); partial reductions leave the reference unchanged. A stop exits the entire executable BTC position, blocking new buys until EMA switches bearish and later bullish. Pending exits retry before any allocation order. No same-open reentry. No final-boundary trade. Fees, spread, slippage, minimum notional and precision match earlier simulations. Marks use 15-minute opens and after fills, not intrabar extrema. Existing sizing code gains an optional deadband argument; the default remains unchanged.

## Evaluation protocol

The five periods are 2024, 2025, 2026 H1, 2026 H2 through Dec 24 exclusive, and 2024–Dec 24 2026 continuous. All are previously studied; none is a pristine holdout. Compare each candidate against the same-period unmodified EMA and passive controls. The goal is after-cost USDT growth; drawdown, turnover, and cost sensitivity are secondary. Avoid interpreting reduced BTC exposure as a new predictive edge. Do not choose thresholds based on final-period results and call them out-of-sample. The next planned stage is explicit optimization with nested chronological validation, followed by prospective testing. No real-funds deployment is authorized.

## Verification

Seven new risk tests and 31 earlier financial simulator tests passed on an extracted copy of the prior research archives with pandas 2.2.3 / NumPy 2.3.5. Includes exact reference-result parity on synthetic data, cap enforcement and minimum-order misses, stop chronology and reentry, weighted entry, failed exit retry and terminal no-trade. Real historical candles are not available in the assistant environment; run the full historical study locally before commit.
