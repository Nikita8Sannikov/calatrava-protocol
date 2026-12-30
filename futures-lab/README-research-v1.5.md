# Calatrava Research v1.5 — dated cash-and-carry

v1.4 user report: 269 contracts (89 BTC, 90 ETH, 90 SOL), 91 distinct expiry times, 2025-03-21 through 2026-12-18. All sampled seven-day windows and metadata succeeded. These windows were 14–7 days before expiry; the last week was not yet verified. The discovery universe is not proven complete. No 2024 contracts returned. All returned deliveryFeeRate fields were empty; do not interpret that as zero.

From repository root, after installing this archive:

```sh
python -m unittest discover -s futures-lab -p 'test_*.py' -v
python futures-lab/dated_carry.py --download
python futures-lab/dated_carry.py
```

Uses `backtests/futures-dated-data-v14.json` and the frozen v1.0 spot datasets (checks exact SHA256). Downloads only the last seven days of each dated contract, 672 aligned trade and mark bars each; independent per-symbol cache, validates complete timestamps and provenance on reuse. A missing candle or unavailable contract fails closed: no fabricated prices or silent exclusions. Public Bybit GET only. No keys, account access or orders. Does not need perpetual data or funding. This is a last-week experiment, not a full listing-to-expiry backtest.

## Fixed experimental design
- Each asset has its own independent $50 or $500 initial virtual wallet. Spot and isolated futures margin share that one wallet; never sum separate portfolios as if they shared $50. No borrowing of spot or margin transfers. One matched spot long and short dated future, isolated 1x, 75% or 90% combined capital budget. Quantity rounded down on the common spot and future grid; both minimum amounts and max futures market size enforced. Spot fees approximated in USDT rather than deducted in base asset. Forced spot exit assumes executable even if below minimum.
- For each discovered expiry, observe the first closed 15-minute candle of the final seven days. Enter at next open only when the observed futures premium is at least 0%, 0.3%, 0.5% or 1%. Previous bar turnover on both markets must be at least 100x the intended notional. This proxy does not establish executable spreads/depth. No same-bar reinvestment at expiry. No overlapping positions within an asset; excluded contracts are not backfilled. Settlement price is used only at delivery. Spot sale at expiry bar open with costs, not at the futures index settlement price. A scheduled entry is not rejected retrospectively based on its eventual P&L.
- Base: spot fee 0.1% each side, futures entry/early exit 0.055%, expiry fee 0.05%, slippage 0.05% each market fill, maintenance margin assumption 0.5%. Stress: 0.2%, 0.11%, 0.1%, 0.15%, 1%, respectively. No funding. Current settlement fee documented by Bybit; historic fees and margin tiers not verified. 10% residual margin/mark notional guard; mark open gaps and intrabar mark highs can still liquidate the short. Liquidation conservatively loses isolated margin and closes spot. Intrabar guard exit uses pessimistic spot low/futures trade high, not observed simultaneous prices; if both levels touched, liquidation takes precedence. Net equity marks estimate early exit costs; drawdown from sampled opens, closes and opposing extrema, with peak carried across cycles.
- Four periods: observed part of 2025 (starts March 14 08:00 UTC), 2026 H1, 2026 H2 (ends Dec 24 00:00 UTC exclusive), continuous. Separate periods reset capital, use only entire weekly cycles contained within each period; boundary-spanning contracts remain in continuous only. Missing expiry weeks remain cash. 3 assets × 2 capital × 2 allocations × 4 entry thresholds × 2 costs × 4 periods = 384 runs. No 2024 result claimed.

Output: `backtests/futures-dated-carry-v15.json` (per-contract events) and `backtests/futures-dated-carry-v15.summary.json` (aggregate metrics). Audit and market-data hashes recorded. No approval or statistical inference; retrospective diagnostic, thresholds fixed before downloading last-week prices. No order book, guaranteed liquidity, verified historical rules, full exchange universe or out-of-sample validation. Tests: 8 new; 156/156 full suite passed in the author environment, with synthetic market data; actual final-week market data not available there.

Official current rules: https://www.bybit.com/en/help-center/article/FAQ-USDT-Perpetual-and-Expiry-Contracts ; https://www.bybit.com/en/help-center/article/Introduction-to-USDT-Perpetual-Expiry-Contract ; https://bybit-exchange.github.io/docs/v5/market/kline
