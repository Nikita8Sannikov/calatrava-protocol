# Portfolio research v0.19

Offline research only. No API keys, network calls, orders or cloud state mutations. Uses the existing Quant Arena and tournament-core execution code.

From `~/calatrava-protocol` with the existing Python environment active:

```sh
python research-lab/export_candles.py --source "$HOME/freqtrade-lab/user_data/data/lora-bybit" --out backtests/research-candles.json
node --import tsx src/portfolio-backtest.ts --split=dev-valid
```

Seven independent portfolios, each starting with 0.0011 BTC. Development is 2023-01-01 through 2025-12-31 UTC; validation is 2026-01-01 through 2026-06-30 UTC. No evaluation of the final period by default. Periods are fresh starts; the holdout is 2026-07-01 through 2026-12-23 UTC, to be evaluated only after freezing the candidate. Some overlapping 2026 history has already been used in earlier experiments, so this is not a globally pristine holdout.

Indicators use only the preceding 32 closed 15-minute candles. Decisions at UTC hour or six-hour boundaries execute at the current candle open (next open after the signal candle), with synthetic bid/ask, 0.1% commission and 0.05% slippage. The default half-spread is 0.01%; the minimum quote order is assumed 1 USDT, quantity step 1e-8, quote step 1e-6; not historical exchange rules. No fees for passive BTC holding. One trade per decision; no leverage. The fixed 10 USDT budget includes fees. Marks at every 15-minute open plus after fills; no forced liquidation; actual intrabar drawdown can be worse. Regime buckets use preceding closed BTC 30-day change (>=5% up, <=-5% down, otherwise sideways), and compound the returns of intervals in each bucket, including entry costs. Bucket returns are attribution, not separate backtests.

Optional sensitivity run (not a change to the cloud): `node --import tsx src/portfolio-backtest.ts --split=dev-valid --min-order=5 --half-spread=0.0005 --out=backtests/portfolio-research-costs.json`. Outputs in `backtests/` are already gitignored.

The Python exporter requires pandas and pyarrow. It rejects gaps, duplicated dates, and unaligned markets rather than silently filling them. Real Feather input has not been tested in the assistant's environment. TypeScript research, quant, and core tests were compiled and executed against synthetic data.
