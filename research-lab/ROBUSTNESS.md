# EMA robustness v0.28

Offline evaluation of the frozen v0.27 two-sleeve candidate and its existing controls. No API calls, orders, model training or cloud changes. Reuses the v0.26/v0.27 simulator rather than changing the strategy implementation. Requires the preceding research files and Python environment.

```sh
python -m unittest discover -s research-lab -p 'test_robustness_backtest.py' -v
python research-lab/robustness_backtest.py
```

Input `backtests/research-candles.json`; output `backtests/ema-robustness-v1.json`. Uses independent starting portfolios (0.0011 BTC) for 2024, 2025, January–June 2026, and July 1–December 24 2026 (end exclusive). Also tests a continuous run from January 1 2024 to December 24 2026, without capital resets. Requires complete BTC candles and exact terminal open; no trade at the terminal boundary. Indicators are calculated from fully closed UTC days. The final period was previously inspected for standalone EMA strategies in v0.20 and is not a pristine holdout; this is the first evaluation of the frozen 50/50 candidate on it, not independent confirmation of a trading edge. Do not tune weights or thresholds against these results.

| Scenario | Fee | Slippage | Half spread | Minimum notional |
|---|---:|---:|---:|---:|
| base | 0.1% | 0.05% | 0.01% | 1 USDT |
| higher_spread | 0.1% | 0.05% | 0.05% | 1 USDT |
| double_fee_slippage | 0.2% | 0.1% | 0.01% | 1 USDT |
| minimum_5 | 0.1% | 0.05% | 0.01% | 5 USDT |
| combined_stress | 0.2% | 0.1% | 0.05% | 5 USDT |

These are fixed hypothetical costs, not measured exchange tariffs or optimized parameters. All five scenarios use identical market inputs. Minimum notional applies independently per sleeve; increased costs and minimums may change execution counts. A sequential context manager temporarily overrides simulator constants and restores them even on error; do not parallelize within one Python process. Terminal equity, USDT/BTC return, drawdown, trades, fees, slippage, skipped orders, exposure and balances are in JSON. Console shows base vs combined stress by period and separate sensitivities for the continuous period. Base results for the first three periods should match v0.27.

Decision criterion: positive net USDT growth and comparison with BTC and USDT controls, with drawdown and trade count considered. The two-sleeve candidate is not expected to exceed the better component ex post; only retain it if diversification is useful. No single historical test authorizes live trading. Five synthetic tests passed in the assistant environment; real historical data are not available there.
