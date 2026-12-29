# Futures Lab v0.6 — research closeout

**Decision: no candidates qualified.** Planned Futures Demo Arena is not started under the existing admission criteria. This is a research decision record, not a runtime gate. No real-money approval.

Source: `backtests/futures-statistical-v06.json` (user-provided report); terminal log reports 87 passing tests and 280 completed v0.2 replays. Data hash: `a8fc668e67be5323c9b679227f0c3afd6fffc08a7b6901e99b8a00074e2046f3`.

## Results

| Version | Continuous configurations | Active, profitable in both cases, no liquidation |
|---|---:|---:|
| futures-historical-v02 | 140 | 5 |
| futures-carver-v03 | 72 | 11 |
| futures-turtle-v04 | 144 | 55 |
| futures-risk-v05 | 96 | 38 |
| Total | 452 | 109 |

Completed simulation runs including v0.1, v0.2 bridge and v0.6 replay: 6,900. These are not independent market samples.

| Screen (independent counts) | Pass | Fail |
|---|---:|---:|
| continuous activity/profit/no liquidation/DD≤30%/20 fills | 55 | 397 |
| active positive no liquidation in every reset period and case | 0 | 452 |
| DSR≥0.95 both cases | 0 | 452 |
| simultaneous block-bootstrap lower bound >0 vs references | 0 | 452 |

## Walk-forward diagnostic

Each cell is the return of the selected configuration in an independently reset next-period run, Base / Stress; not a compoundable switching portfolio.

| Rules / initial USDT | 2025 | 2026 H1 | 2026 H2 |
|---|---:|---:|---:|
| frozen / 50 | -80.42% / -100.00% | -28.68% / -40.23% | -90.95% / -100.00% |
| frozen / 500 | -9.22% / -12.47% | -2.55% / -3.67% | +15.65% / +11.41% |
| snapshot / 50 | +0.00% / +0.00% | +0.00% / +0.00% | +0.00% / +0.00% |
| snapshot / 500 | -2.70% / -3.24% | +2.70% / -3.14% | +18.06% / +13.75% |

## Interpretation

- At $50, zero configurations passed the combined continuous activity, profit, drawdown, fills and liquidation screen. At $500, 55 did, but none passed all screens.
- A 0.001 BTC minimum quantity limits risk sizing. Do not force rounding upward or increase real capital to meet the minimum.
- The best worst-case DSR was approximately 0.640 (Carver 16/64 at $50, only two fills in each scenario).
- No candidate had a positive pointwise 95% cash-excess bootstrap lower bound in both cost scenarios at a 20-day block length.
- All history was explored already; no pristine holdout. Negative evidence is not proof that all futures strategies are unprofitable.

## Next research branch (proposed, not implemented)

Preserve all frozen versions. First audit contract granularity for small virtual capital, then evaluate a small preregistered universe of liquid markets without changing the v0.6 criteria. Keep new research separate from existing Spot tournaments. No new funding or trading deployment is implied.

## Report limitations

- All history was used in research; no pristine holdout. No live approval.
- Invalid zero-recovery or negative equity paths excluded in both scenarios and recorded; no eligibility.
- v0.1 synthetic spot-derived funding baseline excluded from common actual-data panel. v0.2 daily replay optional.
- DSR uses daily Sharpe and observed cross-trial variance; assumes independent observations and uses nominal trial count within capital/rules group, not all historical research. Serial dependence and correlated trials limit interpretation.
- CSCV ranks flat paths at zero; distinct and active-only sensitivities reported. Active-only filtering uses full history; diagnostic, not prospective.
- Walk-forward ranks saved continuous curves on past days and evaluates independent reset runs. Not executable switch portfolio, no combined equity claimed.
- Bootstrap circular blocks of log returns; simultaneous bounds per group, case, block size and reference, not a global proof; nonstationary regimes and model selection remain.
- Perpetual price benchmark ignores costs/funding, is a reference, not a spot backtest.
- Historical exchange rules unverified; screening thresholds chosen after exploration.
