# Calatrava Research v1.4 — dated futures data feasibility

## v1.3 closeout
143/143 reported tests; 48 configurations, 480 historical runs already counted. Eight passed the primary filter, none passed the reset-period, DSR or simultaneous-bootstrap gates. Best minimum DSR: ETH/SOL, $50, 90 days, entry Z=2.5, gross 0.75, 0.847756; just three pair openings. No prospective approvals. See `pairs-selection-lock-v13.json` for audit provenance. This lock is a research record, not an executable trading gate. The uploaded audit hash is a hash of the supplied bytes, which may differ from the original local serialization.

## v1.4 data probe (not a backtest)
Run from repo root:

```sh
python -m unittest discover -s futures-lab -p 'test_*.py' -v
python futures-lab/dated_data_audit.py
```

Output: `backtests/futures-dated-data-v14.json`.

Public Bybit mainnet GET requests only; no credentials, orders or account access. Enumerates USDT linear delivery records in the interval 2024-01-01 to 2026-12-24 UTC (end exclusive), filtered to BTC/ETH/SOL dated-looking USDT symbols. Probes a seven-day 15-minute trade and mark history window from 14 to 7 days before delivery. Requires exactly 672 valid candles in each; errors and gaps are retained, not replaced by perpetual prices. Attempts exact matching linear expiry instrument metadata. Missing metadata or a failed probe is not proof that the underlying data never existed. Delivery endpoint coverage and the symbol filter may be incomplete. Network errors in discovery fail closed. No candles or P&L are fabricated. A complete probe only establishes availability in that sampled window, not full history or historical trading rules. No candidate is approved.

Next only if the data supports it: full listing-to-expiry history, executable matched spot and dated-futures quantities, fees, spot liquidation at settlement, margin/mark risk and no funding. Do not treat cash-and-carry as risk-free.

Official references:
- https://bybit-exchange.github.io/docs/v5/market/delivery-price
- https://bybit-exchange.github.io/docs/v5/market/instrument
- https://bybit-exchange.github.io/docs/v5/market/kline
- https://bybit-exchange.github.io/docs/v5/market/mark-kline
- https://www.bybit.com/en/help-center/article/Introduction-to-USDT-Perpetual-Expiry-Contract

Tests: five new mocked-data tests; all 148 tests passed locally. Live Bybit calls not verified in this environment.
