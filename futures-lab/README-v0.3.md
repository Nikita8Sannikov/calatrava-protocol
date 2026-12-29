# Calatrava Futures Lab v0.3 — Carver-inspired EWMAC research

This is an additive offline experiment. Keep v0.1/v0.2, their JSON reports, and all spot tournaments unchanged. Extract these three files over the repository root, with v0.2 installed. No API requests, credentials, or orders. Python + NumPy (same dependencies as v0.2).

```bash
python -m unittest discover -s futures-lab -p 'test_*.py' -v
python futures-lab/carver_engine.py
```

Uses the previously downloaded `backtests/bybit-futures-v02/bybit-linear-btcusdt.json`. Writes `backtests/futures-carver-v03.json` atomically. No need to download it again. The SHA-256 is stored in the report. Five periods, 144 runs each = 720. Daily equity curves are included for later statistical work.

## Method and scope

References: Robert Carver, *Systematic Trading*, chapter 7/appendix B; author example https://github.com/robcarver17/systematictradingexamples/blob/master/ewmac.py ; *Advanced Futures Trading Strategies*, forecast scaling, combining forecasts and position buffering. See also https://qoppac.blogspot.com/2015/12/pysystemtrade.html and https://qoppac.blogspot.com/2016/03/diversification-and-small-account-size.html.

This is an adaptation, not a replication of Carver's complete diversified futures system. We use EWMAC(8,32), (16,64), (32,128); the 35-day sample standard deviation of price changes normalizes the EMA differences. Each scalar is calibrated solely on finite 2023 observations (at least 60), so the average absolute *uncapped* calibration forecast is 10. Forecasts are capped at +/-20. The ensemble is an equally weighted mean, no diversification multiplier. The volatility of percentage daily returns over 35 days, annualized using sqrt(365), controls target position sizing. Signals use the previous fully closed UTC day only. No training or tuning on 2024–26 outcomes.

The signed target notional / equity is `clip((forecast / 10) * annual_vol_target / annual_asset_vol, -2, +2)`. Long-flat clips negatives to zero. The sign-only ensemble control substitutes +/-10 to isolate continuous forecast strength. The 20/40/80% annual risk targets, 2x target exposure cap, 5x fixed isolated margin setting and 10% target-quantity buffer are explicit experimental assumptions, not proven or prescribed optimal parameters. The exposure cap is for daily target positions, not actual intraday leverage, and actual exposure can exceed it after market moves, fees or due to buffering. No upward rounding or forced trade if the risk target is smaller than one lot. The 5x venue margin setting does not mean a 5x portfolio exposure. Incremental adds, partial reductions, flips, fees and weighted average entry are modeled.

Two capital sizes (50, 500 USDT) diagnose quantity granularity; 500 is a virtual research control, not a recommendation to add money. Two rule profiles: frozen v0.2 assumptions, and the instrument snapshot from the downloaded dataset. The latter is sensitivity only, not verified historical rules. Stress uses the previous stress fee/slippage/maintenance and 2 bps surcharge per historical funding event. Reduce-only orders are assumed exempt from minimum notional; opening/increasing positions must satisfy min notional and quantity. Proportional isolated margin release on reductions, funding credit to cash and isolated liquidation are simplified models, not exact Bybit accounting. Trade candles drive execution, mark candles drive liquidation; funding settlement mark is approximated by bar open. Full terminal valuation deducts modeled exit costs but does not count a terminal exit as an execution. Intrabar mark/trade ordering is unknown. No actual order-book depth, liquidation fees, historical risk tiers or precise settlement timing. Volatility target is not a loss limit.

Daily equity observations are close-based except final valuation at terminal open; initial value is in each row. `maxDrawdownPct` also observes adverse trade extrema and liquidation events. Ranking by worst of base/stress is descriptive; the overlapping continuous period is not independent evidence. No new out-of-sample evidence is created by evaluating already inspected dates. The report lists active, profitable and zero-liquidation matched configurations across all five periods and both cases; no claim of significance. v0.6 is reserved for formal selection adjustments.

## v0.2 result checkpoint (user's report, 2026-12-28)

139489 trade + 139489 mark bars, 4360 funding events; 2100 simulations. Input SHA256 `a8fc668e67be5323c9b679227f0c3afd6fffc08a7b6901e99b8a00074e2046f3`. Zero matched configurations profitable and active without liquidation across every period and base/stress; 2025 stress had zero profitable active configurations. In continuous base, 18/80 active profitable, 57/80 experienced liquidation. Continuous stress, 7/80 active profitable, 56/80 experienced liquidation. Five continuous matched survivors had stress DD between 59.6% and 84.5%. Thus retain the v0.2 baseline and explore controlled sizing, rather than optimize the winning leverage.

## Test status

46 tests (33 from v0.2, 13 new), including synthetic report generation, passed locally in the authoring environment. Actual v0.3 historical data are not in that environment; run on the existing local dataset. No exchange access needed.
