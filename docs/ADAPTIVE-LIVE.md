# Adaptive Arena v0.29 — prospective paper trading

The frozen v0.27 hypothesis divides 0.0011 BTC into two independently funded sleeves of 0.00055 BTC at initialization. The slow sleeve uses daily EMA50/200; the fast sleeve uses the daily price/EMA50 ±2% band. The sleeves never transfer funds or rebalance. Their marked equity is summed, and drawdown is calculated from aggregate equity (not the average of individual drawdowns). The existing order simulator enforces minimum notional, minimum quantity and rounding independently for every sleeve. Each control has its own independent 0.0011 BTC portfolio.

The new `adaptive` cohort contains the candidate, full-size EMA50/200 and EMA50Band controls, Hold BTC and Hold USDT. All five start at the same successful snapshot, using the same market data and execution assumptions. Existing cohorts and their start dates are unchanged. Do not rank new and old groups by raw equity because their starting dates differ.

The scheduler marks equity hourly; it decides at most once per UTC day, at the first successful available snapshot. It uses only closed daily candles, retains the initial EMA seed, and rejects gaps or revised overlapping daily closes. A missed day is reported, not backfilled with invented historical trades. The initial EMA seed may differ from that of the older Regime group because the rolling history begins at a later date. When both cohorts need daily candles in the same run, they share one public Kraken request. No new inference requests, wallet calls, credentials or real orders. Normal existing simulation fees and slippage still apply. Hourly marks and live bid/ask differ from offline 15m marks and synthetic spread.

The cohort has a separate 365-day horizon, starts only while Main is active, and freezes at its last successful snapshot before its deadline. This is a research policy, not sufficient statistical proof by itself. v0.24 lifecycle metadata without the new duration is accepted; old portfolio history is not reset. JSON stores compact hourly equity observations and detailed daily decisions. Monitor GitHub state file size as both year-long cohorts accumulate history.

The dashboard displays only the new cohort's matched comparisons. No additional fetch or CSS changes. The older Market Regime Arena remains in place. No CatBoost deployment: classification and financial validation were weak. No parameter search or new weighting based on the final-period backtest.

## Verification

```sh
npm run typecheck
node --import tsx --test src/*.test.ts
```

In the assistant runtime, six adaptive tests and nine lifecycle tests passed against reconstructed existing core code and the existing regime module. The full repository build, live Kraken integration and real browser rendering were not tested. Syntax checks passed for both updated dashboard scripts. After deployment, look for `Adaptive cohort:` and inspect `state.adaptive` and `lifecycle.durationsMs.adaptive`. Never reset the data branch to initialize a candidate. No real trading is authorized by this experiment.
