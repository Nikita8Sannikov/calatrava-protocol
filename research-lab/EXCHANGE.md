# v0.36 — cross-exchange robustness

Research only. No new optimization, orders, API keys, or changes to the cloud tournament.

## Run from project root

```sh
python -m unittest discover -s research-lab -p 'test_exchange_backtest.py' -v
python research-lab/exchange_backtest.py
```

Uses existing dependencies of v0.34 and v0.32. Requires `backtests/research-candles.json` and both `backtests/ema-optuna-4000/frozen.json` and `report.json` from the 1000-trial-per-family run. Validates Bybit development/evaluation digests and the frozen selections against those reports. Other optimization budgets are deliberately not accepted. The input Bybit file is assumed to be the original spot export.

Downloads public Binance Spot BTCUSDT 15m archives from https://data.binance.vision/ with no API keys. Monthly archives for complete months, daily archives for partial months, through the terminal open on 2026-12-24. Verifies each ZIP using the published `.CHECKSUM` file. Handles spot timestamps in microseconds since 2025-01-01 (https://github.com/binance/binance-public-data). Caches archives under `backtests/binance-archives`; reuses an existing `backtests/binance-btc-15m.json` after checking metadata, coverage and OHLCV validity. Cached JSON is not reauthenticated against the ZIPs; remove it to rebuild from verified archives. Missing, duplicate, unordered or corrupt candles fail, except for the exact five missing warmup bars from 2023-03-24 12:45 UTC to 14:00 UTC (exclusive). Binance confirmed spot maintenance and resumption at 14:00 UTC: https://www.binance.com/en/support/announcement/detail/813a31506e9f478ea8c1058b425df87a . For this exception only, align the input grid using the last observed close (flat OHLC, zero volume). No trades occur in warmup and the actual daily close remains unchanged. Record the exact gap and source in `warmup_gaps` and the final report. All other gaps, including any gap in evaluated periods, remain fatal. No change to optimization or the execution engine. If download fails, rerun; verified archives are cached. A corrupt cached archive and its checksum must be removed before retrying. Archive availability on the user's network has not been tested.

## Comparison

14 fixed candidates: four original families, four configurations frozen in v0.34's 4000-trial run, two passive benchmarks, and the two previously studied stop5 and vol2+stop5 variants for each of Band and Volatility. Both exchanges use the same BTC warmup start, UTC boundaries, 0.0011 BTC per independent period, simulator, costs (base / combined stress) and terminal-open valuation. Periods: 2024, 2025, 2026 H1, 2026 H2 through Dec 24, and continuous 2024–Dec 24 2026. No future data used by trading decisions. No search or selection on Binance. The identical simulated costs isolate price-series differences; they do not reproduce Binance's actual fees, spread, liquidity or execution. Same underlying BTC market, same calendar and previously studied periods: cross-exchange agreement is robustness evidence, not an untouched holdout or proof of profitability. The optimized fixed configurations here are distinct from the periodically refit walk-forward configurations in v0.35.

Output: `backtests/ema-exchange-v1.json` (refuses to overwrite existing report, use `--out` to specify a fresh path). Report includes dataset hashes, frozen manifest hash, exact configurations and both cost scenarios with returns, drawdown, trades, fees and differences in percentage points. Inspect base and stressed performance against original and passive controls before selecting any prospective paper candidate. Real money remains out of scope.

## Tests

Synthetic ZIPs and checksums, both timestamp units, invalid candle rejection, cache verification, gap rejection, frozen manifest selection, and actual financial engine comparison on synthetic OHLCV. Network downloads and real alternate-exchange historical returns require a local run. If macOS Python cannot verify TLS, install certifi and use `SSL_CERT_FILE="$(python -m certifi)" python research-lab/exchange_backtest.py`. Do not disable certificate verification.
