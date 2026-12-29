# Calatrava Futures Lab v0.5 — Risk Engine

Offline research only. No exchange requests, credentials, orders, or changes to earlier versions.

## Run from project root

```bash
python -m unittest discover -s futures-lab -p 'test_*.py' -v
python futures-lab/risk_engine.py
```

Requires the installed v0.2 and v0.3 modules, NumPy and the existing
`backtests/bybit-futures-v02/bybit-linear-btcusdt.json`. No redownload.
Output: `backtests/futures-risk-v05.json` (atomic replacement, no NaN).

## Frozen research design

960 runs = 5 periods × 2 rule profiles × 2 initial balances ($50/$500) ×
3 directional signals × 2 directions × 4 risk policies × 2 cost scenarios.
The continuous period overlaps the four reset periods. They are not independent observations.

Signals: daily EMA50/200 direction with 1x target exposure, Carver ensemble
with 40% annual target volatility, and a mathematical hybrid (same Carver
position only when its direction agrees with EMA50/200). No LLM/ML involved.
Forecast scaling uses 2023 only, as in v0.3. All decisions use completed days.

Policies: control, CPPI cap, drawdown taper, both. CPPI-inspired overlay limits
absolute target exposure in USDT to 3 × max(0, equity − 0.8 × initial equity).
It cannot increase the underlying target. Drawdown taper reduces the remaining
exposure linearly from 100% at 10% drawdown to zero at 25% drawdown, measured
against observed account high-water mark. This may permanently freeze a sleeve
in cash. No automatic reset. Parameters are hypotheses, not fitted values.

Risk overlay is checked at UTC day open, after gap liquidation and funding.
No upward quantity rounding, no buffering of reductions, a 10% add-only buffer.
All arms use the same 2x isolated leverage and 2x target exposure cap; exposure
may drift between decisions. Different from v0.3's 5x isolated leverage, so
compare v0.5 arms against their own control, not as a clean causal comparison
against v0.3. Existing Turtle engine/report is retained unchanged; this overlay
is tested on daily target-position strategies, not intraday Turtle pyramiding.

Historical trade/mark candles and funding are from v0.2. Rule snapshots are
sensitivity assumptions, not verified historical exchange rules. Fees, slippage
and additional adverse funding follow v0.3. Liquidation is still an approximation.
CPPI is NOT a guarantee: gap risk, funding, liquidation and discrete rebalancing
can breach the floor. Intrabar OHLC ordering is unknown; adverse mark extrema
are checked before trade-price drawdown observation, consistent with v0.3.
Cash is assumed to earn zero. Floor breaches are measured on sampled model equity.

Report includes observed maximum drawdown, minimum equity, floor breaches and
shortfall, daily equity, descriptive annualized volatility and Sharpe (zero
risk-free rate, null for zero volatility), historical daily ES95 (mean of worst
ceil(5% × n) daily returns, reported as loss), fills, funding, fees, and paired
control comparisons. Inactive runs are counted separately; a flat cash result
is not profitable. Statistical selection, bootstrap, PBO and DSR belong to v0.6.
The full historical experiment has not been run in the build environment.

Method references: Black & Perold, Theory of constant proportion portfolio
insurance, DOI 10.1016/0165-1889(92)90043-E; Cont & Tankov, Constant Proportion
Portfolio Insurance in Presence of Jumps in Asset Prices (2007), SSRN 1021084.
