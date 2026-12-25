# Market regime research v0.20

Offline extension of v0.19. No external API, orders, or cloud changes. Uses the same `portfolio-backtest` history reader/snapshot and `tournament-core` fill simulator. All portfolios start with 0.0011 BTC independently in each selected period. The continuous `full` run initializes each portfolio only once. Reuse `backtests/research-candles.json`.

## Reproduce

```sh
cd ~/calatrava-protocol
npm run typecheck
node --import tsx --test src/regime-backtest.test.ts src/portfolio-backtest.test.ts src/quant.test.ts src/tournament.test.ts
node --import tsx src/regime-backtest.ts --split=dev-valid --out=backtests/regime-research-v1.json
```

Nine fixed candidates (not optimized):
- Hold BTC, Hold USDT (passive controls).
- Price vs daily EMA20: BTC above, cash below.
- Price vs daily EMA50 with +/-2% hysteresis.
- Daily EMA20/50 crossover and EMA50/200 crossover: BTC above, cash below.
- Price vs daily EMA50 with hysteresis half-width max(1%, standard deviation of last 20 daily simple returns).
- Adaptive fixed and proportional: EMA20/50 gap >1% = bull (sell executable altcoin holdings first, then allocate available cash to BTC), <-1% = bear (sell largest executable holding first); otherwise sideways (6h momentum entries/exits using the existing breakout and EMA21 signal definitions). Sideways entries use up to 10 USDT or 25% of equity, respectively. Both use all available cash for bull BTC allocation and full asset exits. One fill per six-hour slot; rotation may take multiple slots. Dust may remain due to order minimums. No leverage.

Daily features use fully closed UTC days only. EMAs are SMA-seeded and remain unavailable until their full seed windows are present; until then keep initial BTC. Volatility uses 20 daily returns. `readyAt` reports first eligible decision date. Daily strategies use next daily open; adaptive uses six-hour slots. Marks use every 15-minute open and post-fill, not intrabar lows. No forced end liquidation. Default simulated costs match v0.19 (0.1% fee, 0.05% slippage, 0.01% assumed half spread, 1 USDT minimum order; precision 1e-8 base / 1e-6 quote). The 100% BTC/cash rules are research hypotheses, not live recommendations. The 25% size applies to sideways buys only; no partial sells.

## Research protocol

- Development: 2023-01-01 to 2026-01-01 UTC.
- Validation: 2026-01-01 to 2026-07-01 UTC.
- Final evaluation: 2026-07-01 to 2026-12-24 UTC (end exclusive).
- Continuous evaluation: 2023-01-01 to 2026-12-24 UTC (end exclusive).

Development, validation and final evaluation reset capital at their respective starts but may use earlier history to seed indicators. The continuous evaluation does not reset capital, positions, strategy state or drawdown tracking at period boundaries. Some final-period history was already used in earlier experiments, so it is not globally untouched. Do not tune parameters using final results. The continuous evaluation combines previously studied periods and is descriptive, not an independent out-of-sample test.

Reports contain results, costs, exposure, turnover, skipped orders and regime bar counts. Those counts describe market state, not regime-specific return attribution. Compare matching periods with the v0.19 report.

## Cost sensitivity

Optional sensitivity command (changes both minimum order and half spread):

```sh
node --import tsx src/regime-backtest.ts --split=dev-valid --min-order=5 --half-spread=0.0005 --out=backtests/regime-research-stress.json
```

Reported EMA50/200 comparison for the increased-spread experiment:

| Period | Baseline final USDT | Increased-spread final USDT | Difference |
|---|---:|---:|---:|
| Development | 101.27 | 101.23 | -0.04 |
| Validation | 96.25 | 96.21 | -0.04 |

The reported effect is small for this strategy on these periods. The exact flags used for that comparison were not included with the reported results; the optional combined sensitivity command above is not asserted to be the exact experiment. This does not establish robustness to arbitrary execution costs or market conditions.

## Final historical evaluation

```sh
node --import tsx src/regime-backtest.ts --split=test --out=backtests/regime-research-final.json
```

Initial equity: 64.4941 USDT (110,000 satoshis). Results from the local run:

| Strategy | Final USDT | Return USDT % | Return BTC % | Max USDT drawdown % | Trades |
|---|---:|---:|---:|---:|---:|
| volatilityEMA50 | 68.93 | 6.87 | 33.14 | 10.79 | 5 |
| priceEMA50Band | 67.99 | 5.42 | 31.33 | 10.79 | 5 |
| crossEMA20_50 | 67.51 | 4.68 | 30.41 | 12.37 | 3 |
| holdUSDT | 64.39 | -0.16 | 24.38 | 0.16 | 1 |
| adaptiveFixed10 | 63.22 | -1.98 | 22.11 | 11.03 | 25 |
| adaptivePct25 | 62.81 | -2.60 | 21.34 | 11.17 | 25 |
| priceEMA20 | 59.80 | -7.28 | 15.52 | 20.00 | 29 |
| crossEMA50_200 | 52.38 | -18.79 | 1.18 | 28.86 | 3 |
| holdBTC | 51.77 | -19.73 | 0.00 | 52.64 | 0 |

EMA50/200 slightly outperformed holding BTC but lost dollar-denominated equity and underperformed holding USDT. It did not meet the positive dollar-return objective in this evaluation. The three highest-return strategies had positive dollar returns, but this period must not be used to tune parameters or claim a newly selected winner has passed independent validation.

## Continuous historical evaluation

```sh
node --import tsx src/regime-backtest.ts --split=full --out=backtests/regime-research-full.json
```

Initial equity: 18.19598 USDT (110,000 satoshis). Results from the local run:

| Strategy | Final USDT | Return USDT % | Return BTC % | Max USDT drawdown % | Trades | Fees USDT |
|---|---:|---:|---:|---:|---:|---:|
| crossEMA50_200 | 82.38 | 352.72 | 59.13 | 41.40 | 3 | 0.28 |
| priceEMA50Band | 73.72 | 305.16 | 42.41 | 33.52 | 37 | 1.99 |
| volatilityEMA50 | 60.79 | 234.10 | 17.43 | 38.68 | 41 | 1.94 |
| crossEMA20_50 | 59.19 | 225.29 | 14.33 | 42.95 | 23 | 1.24 |
| holdBTC | 51.77 | 184.51 | 0.00 | 67.20 | 0 | 0.00 |
| adaptiveFixed10 | 51.40 | 182.50 | -0.71 | 36.62 | 239 | 3.16 |
| adaptivePct25 | 49.33 | 171.11 | -4.71 | 36.55 | 239 | 3.25 |
| priceEMA20 | 37.52 | 106.20 | -27.52 | 36.70 | 167 | 5.90 |
| holdUSDT | 18.17 | -0.16 | -64.91 | 0.16 | 1 | 0.02 |

EMA50/200 had the highest final equity (82.38 USDT versus 51.77 USDT for holding BTC), with 59.13% higher BTC-equivalent final equity than holding BTC. However, three fills (one buy and two sells) provide very limited evidence of repeatability, and a 41.40% maximum dollar drawdown is substantial. The EMA50 band strategy had lower dollar drawdown than EMA50/200, while the volatility strategy had the highest dollar return in the final six-month evaluation. The adaptive strategies did not outperform holding BTC over the continuous period.

## Research conclusion and next phase

The primary performance objective is growth of dollar-denominated equity after costs. BTC-equivalent equity, drawdown, exposure and turnover are secondary diagnostic metrics. Positive historical dollar returns alone are insufficient evidence of a trading edge, especially when the underlying asset also appreciated.

Retain `crossEMA50_200`, `priceEMA50Band` and `volatilityEMA50` as candidates for prospective demo comparison with unchanged parameters, alongside passive BTC and USDT controls. Candidate selection used historical results, including the final evaluation; new, prospective data are required for independent assessment. Compare on common start dates, execution assumptions and starting capital. Do not infer expected future returns from the reported historical returns. No real-fund deployment is authorized by this research. Cloud integration is a separate, pending step.

## Verification

Seven new tests and 19 existing targeted tests were reported passing in the earlier reconstructed checkout with Node 22 and TypeScript 5.8.3. Whole-repo typecheck there was blocked by a missing preexisting `src/news.ts` not included in the archived patches.

On the user's local checkout after adding `--split=full`:
- `npm run typecheck`: passed.
- `node --import tsx --test src/regime-backtest.test.ts`: 7/7 passed.
- Final and continuous historical runs completed successfully; their console results are recorded above.

The combined targeted test command should be rerun on the current local checkout before commit. Historical reports were transcribed from the supplied console outputs; the raw JSON files and historical candles were not independently audited in the assistant runtime. No cloud or real trading changes were made as part of this offline research.
