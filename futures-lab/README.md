# Calatrava Futures Lab — v0.2

Offline, virtual $50 research only. No exchange credentials, order endpoints, real funds, Git changes, or spot-tournament modifications. Python 3.10+ and NumPy. The three v0.1 source files are retained (README-v0.1.md is the original README; both Python files are unchanged).

## Run from the Calatrava Protocol root

```sh
python -m unittest discover -s futures-lab -p 'test_*.py' -v
python futures-lab/download_bybit_history.py
python futures-lab/futures_historical.py
```

Downloader: public Bybit linear BTCUSDT 15m trade OHLCV and mark OHLC, actual signed funding timestamps/rates, current instrument and margin tier snapshot. Default start 2023-01-01, end exclusive 2026-12-24 00:15 UTC (the extra candle supplies the terminal open; its later prices are never used by simulation). Downloads 139k-ish bars per price series, pages cached under `backtests/bybit-futures-v02/pages/`. Re-run same command to resume validated pages. No synthetic candles or missing funding filled with zero. Funding timestamps must be bar-aligned and gaps cannot exceed 8 hours; shorter missing intervals are not independently detectable. Diagnostic `--allow-funding-gaps` exports flagged data but backtester refuses it. Manifest records SHA256, counts and current rules. If the API fails, inspect the error; don't silently switch to spot history.

Output `backtests/futures-historical-v02.json` contains all 2,100 runs (140 configs x 5 overlapping periods x 3 scenarios). Same five EMA directional signals, 7 fixed leverages, 2 margin fractions and 2 direction modes as v0.1. `--no-bridge` reduces to 1,400 runs. No optimization, no dynamic exposure yet. Start each period with 50 USDT cash. Use `python futures-lab/futures_backtest.py` for unchanged original proxy test.

## Scenarios

| case | funding | prices | fee / slip per side | assumed maintenance |
|---|---|---|---|---|
| bridge | v0.1 +0.01% every 8h (isolated margin), trade open valuation | perpetual trade + mark | 0.055% / 0.05% | 0.5% |
| base | signed observed rate, approximated settlement mark open | perpetual trade + mark | 0.055% / 0.05% | 0.5% |
| stress | actual signed rate + 0.02 percentage point adverse debit per event | perpetual trade + mark | 0.11% / 0.15% | 1% |

Bridge is an intermediate diagnostic, not strict single-factor attribution: the underlying prices and liquidation trigger change versus v0.1, and actual base changes funding cash allocation as well as rates versus bridge. Funding debit uses available cash first then isolated margin; credits modeled as cash. Existing position at bar open: mark liquidation check, funding if scheduled, then discretionary trade. Newly opened positions don't pay that bar's already-processed settlement. Exact execution near settlement is not modeled. Liquidation checked on adverse mark extreme; fills estimated using perpetual trade open and slippage. Terminal open is valuation only (no discretionary trade/funding; liquidation check retained). Fees are assumed, not authenticated account tariffs. Funding timestamp price approximated by mark candle open; no exact intrabar ordering, order book, partial liquidation or historical tier deductions. Full isolated margin lost on modeled liquidation. Drawdown uses sampled trade-price exit equity including costs and adverse extrema, not an exact tick-by-tick drawdown. Report funding debits/credits under stress are net of surcharge at each event. `fills` counts opens + discretionary closes, excluding liquidations (reported separately).

The original fixed minimum notional 100 USDT and quantity step 0.001 BTC, and the assumed maintenance rates are deliberately preserved for comparison. Current rule snapshot is **metadata only**, NOT applied to past trading, and historical rules not verified. `perpetualPriceControlNoCosts` is price-only reference, not a funded futures position or actual spot benchmark. `allPeriodsBothScenarios` reports identical configurations that trade, end >50 and have zero modeled liquidations in every reported period under base/stress; this is a descriptive screening rule, not evidence of future profit. Loss flags are historical observations, not probabilities. Overlap between continuous and split periods precludes treating them as independent samples. No live API integration run in sandbox (DNS unavailable); 33 unit/synthetic integration tests executed locally in sandbox.

Docs: https://bybit-exchange.github.io/docs/v5/market/kline ; https://bybit-exchange.github.io/docs/v5/market/mark-kline ; https://bybit-exchange.github.io/docs/v5/market/history-fund-rate ; https://bybit-exchange.github.io/docs/v5/market/instrument ; https://bybit-exchange.github.io/docs/v5/market/risk-limit ; https://www.bybit.com/en/help-center/article/Funding-fee-calculation
