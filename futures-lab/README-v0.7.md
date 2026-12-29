# Calatrava Multi-Asset Futures Lab v0.7 — transfer experiment

Research only. No orders, credentials, exchange account, AI requests or changes to existing Spot/Futures experiments. This is the first multi-market **single-asset** comparison, not a diversified portfolio. No candidate is approved for prospective or real trading.

## Run from project root

```sh
python -m unittest discover -s futures-lab -p 'test_*.py' -v
python futures-lab/download_multi_history.py
python futures-lab/multi_asset_engine.py
```

The first command runs the 87 existing tests plus 8 new tests. The downloader fetches ETHUSDT and SOLUSDT using public Bybit endpoints, with separate resumable page caches. The existing BTCUSDT dataset remains untouched. If interrupted, repeat the download command; previously validated pages are reused. The data must cover exactly 2023-01-01 through 2026-12-24 00:15 UTC (exclusive). The last bar is used only for the terminal open at 00:00 UTC. A different launch date, missing/duplicate candles, funding gaps greater than 8h, non-bar-aligned funding or incomplete boundaries fail the run rather than inventing history. A genuine venue interval change may require a separate documented data investigation.

Bybit references: https://bybit-exchange.github.io/docs/v5/market/instrument ; https://bybit-exchange.github.io/docs/v5/market/kline ; https://bybit-exchange.github.io/docs/v5/market/mark-kline ; https://bybit-exchange.github.io/docs/v5/market/history-fund-rate ; https://bybit-exchange.github.io/docs/v5/market/risk-limit .

The downloader prints actual instrument lot sizes and tick sizes; values for ETH/SOL were not live-verified during development. It writes each dataset and manifest under `backtests/bybit-multi-v07/<SYMBOL>/`. BTC uses `backtests/bybit-futures-v02/bybit-linear-btcusdt.json`. Snapshots reflect download times, not verified historical exchange rules. The BTC rules snapshot is the one already stored in that file.

## Frozen matrix

- BTCUSDT, ETHUSDT, SOLUSDT; independent virtual accounts of 50 and 500 USDT. The larger balance is a diagnostic, not a deposit recommendation.
- 18 Carver configurations (v0.3), 36 Turtle (v0.4), 24 Risk (v0.5). Parameters unchanged. Carver scalar calibration remains per asset using only 2023 and the original formula. All three use the same historical periods and the same base/stress cost assumptions, except contract-specific minimum size, notional, tick and maintenance margin. Turtle uses each instrument's snapshot tick size via scoped, sequential reuse of the old module; no modifications to old files.
- 5 periods, 2 cost cases, 2 capital sizes: 1,560 runs per symbol; 4,680 total. No selection of asset-specific parameters. Fixed isolated leverage as in the original engines (5x Carver/Turtle, 2x Risk), not guaranteed portfolio exposure. Stress adds 2 bps to each observed funding event. Higher-frequency funding therefore implies higher stress debit frequency.
- Minimum quantities are floored, not rounded up to force trades. Unsupported snapshot (minQty != qtyStep, insufficient allowed leverage, etc.) fails rather than guessing. Current contract rules are used as a historical sensitivity scenario. The simulation inherits simplified liquidation, funding/mark-time approximations, no historical tier changes/order-book depth/partial liquidation, sampled drawdown and ambiguous intrabar ordering. It does not model all venue restrictions such as price bands and max-order sizes. Lowest maintenance tier only, as in prior engines; not a production execution model. Actual order validity is not established by these results.
- Cash and no-cost perpetual price change are reference controls. No-cost price change is not an executable perpetual holding strategy. No new portfolio diversification or joint capital allocation yet.

## Outputs

`backtests/futures-multi-v07/{BTCUSDT,ETHUSDT,SOLUSDT}.json` contain all runs, daily net equity and instrument assumptions. `summary.json` contains compact per-market counts, top retrospective results, minimum-notional diagnostics (at daily opens, excluding fees), and matched configuration comparisons across the selected markets. A primary screen requires activity, profit, zero liquidations, <=30% drawdown and >=20 fills in both cases on continuous history. The all-period screen additionally reports active positive no-liquidation results in every period/case (separate criterion, not a statistical pass). None of these is an independent out-of-sample validation. The previously researched BTC history is reused; ETH/SOL transfer is retrospective, with potential market-selection bias. DSR/PBO/bootstrap and portfolio correlation/allocation are separate subsequent steps. The report explicitly sets `statisticalScreenPerformed=false` and `prospectiveApproved=[]`.

For targeted diagnostics, `python futures-lab/multi_asset_engine.py --symbols ETHUSDT` writes only that asset's report and a summary scoped to that selection. Run without `--symbols` for the full comparison. Keep all data under ignored `backtests/`, not in Git. The full historical matrix was not executed in the development sandbox; all 95 unit/integration tests passed, including a 312-run synthetic two-day matrix and report serialization. No live ETH/SOL data was downloaded in the sandbox.
