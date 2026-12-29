# Multi-Asset Futures Lab v0.9 — closeout

Recorded 2026-12-29. Source: completed local statistical report, 664 nominal configurations / 6,640 saved historical runs, 109 user-reported unit tests passing. The 6,640 runs were already counted in v0.7/v0.8, not new simulations in v0.9.

## Decision

No retrospective passes. No prospective approvals. Futures Demo Arena remains unstarted. No real trading approval. No criteria changed.

## Results

| Screen | Passed | Failed |
|---|---:|---:|
| primary | 138 | 526 |
| allPeriods | 16 | 648 |
| dsr | 0 | 664 |
| bootstrap | 0 | 664 |

Failure counts overlap. 11 rows pass both primary and all-period screens, representing eight v0.7 configurations and three matching v0.8 duplicates. All fail DSR and bootstrap. No candidate has a positive pointwise 95% lower bound in both cases for either reference at any of the three block sizes.

## Research-only shortlist (not approved)

| Capital | System | Risk per N | Units | Base final | Stress final | Worst DD | Stress DSR |
|---:|---|---:|---:|---:|---:|---:|---:|
| 50 | s1-filtered | 2% | 1 | 72.27 | 68.63 | 17.67% | 0.2717 |
| 50 | s1-unfiltered | 2% | 1 | 75.38 | 70.89 | 17.42% | 0.2831 |
| 500 | s1-unfiltered | 0.5% | 1 | 586.86 | 557.41 | 5.57% | 0.2660 |
| 500 | s1-unfiltered | 0.5% | 4 | 759.73 | 664.98 | 17.00% | 0.2136 |
| 500 | s1-unfiltered | 1% | 1 | 666.63 | 618.23 | 11.58% | 0.2495 |
| 500 | s1-unfiltered | 2% | 1 | 869.18 | 707.18 | 23.11% | 0.2068 |
| 500 | s2 | 0.5% | 1 | 574.22 | 555.35 | 5.65% | 0.2491 |
| 500 | s2 | 1% | 1 | 693.98 | 643.72 | 12.65% | 0.3006 |

All are ETHUSDT, long-short. Risk per N is a sizing parameter, not a maximum loss guarantee. No real funds implied by either capital.

## Next research (proposal, not implemented)

Freeze the shortlist; do not retune against the same 2024–2026 history. Consider an independent, read-only shadow experiment with a fixed protocol, prospective market observations, and cash and passive controls. This is evidence collection, not Demo Arena admission. Separately investigate new economic hypotheses (e.g. funding/basis effects) with data and costs appropriate to the hypothesis, without assuming an edge.

## Limitations

- All history is already observed; no pristine holdout. No real or demo execution approval.
- The v0.7 and v0.8 engines differ in execution and risk bookkeeping; repeated configurations are retained and duplicate daily return paths flagged, not treated as independent evidence.
- Nominal DSR count includes both scenarios and all current trials at each capital; prior sensitivity adds 904 nominal v0.6 trials using current cross-trial dispersion, not a full global DSR. DSR assumes independent observations.
- PBO ranks flat curves at zero; distinct and active-only diagnostics are not prospective evidence.
- Circular bootstrap uses shared dates, simultaneous lower bounds across all log-valid configs, cases and both references per capital/block length. Nonstationarity remains. Bankrupt paths cannot qualify.
- Walk-forward ranks past continuous curves and evaluates independent reset runs, not an executable switching strategy.
- Price proxies use fixed equal-weight starting quantities and omit costs/funding. Data hashes are cross-checked between reports, not re-read from raw candles. Historical exchange rules remain unverified.
- This file records a research decision; it is not an executable trading gate. Research-only candidates are not approved for demo execution or real trading.
