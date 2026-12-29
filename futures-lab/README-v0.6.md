# Futures Lab v0.6 — retrospective statistical selection

Offline research only. Existing engines and reports are unchanged. No API keys, orders, or network calls.

From the project root, after committing v0.5:

```bash
python -m unittest discover -s futures-lab -p 'test_*.py' -v
python futures-lab/statistical_selection.py
```

Inputs in `backtests/`: `futures-historical-v02.json`, `futures-carver-v03.json`, `futures-turtle-v04.json`, `futures-risk-v05.json`, and `bybit-futures-v02/bybit-linear-btcusdt.json`. All report hashes and the raw dataset hash must match. Output: `backtests/futures-statistical-v06.json` (atomic replace). No history download needed.

v0.2 lacked daily paths; its original simulation is reproduced for the 280 continuous Base/Stress runs, recording daily values and validating final equity, drawdown, opens, fills, liquidations, funding, and fees against the original report. Full raw-history replay was not performed in the assistant environment; synthetic parity tests were. `--skip-replay` is a quick incomplete diagnostic on the v0.3–v0.5 reports; it omits the raw price benchmark, and cannot pass the full screen.

Methods:
- 4 capital/rules cohorts; Base and Stress evaluated separately. v0.1 uses approximate spot data and is not part of this actual-data comparison. v0.2 Bridge is not a candidate. 452 configurations total before invalid-path exclusions (140 v0.2 + 312 v0.3–v0.5).
- Daily returns from initial equity plus each UTC end-of-day equity; final valuation is inherited from original simulator. Ruined curves get a -100% return and zero thereafter; undefined negative/zero-recovery paths excluded and explicitly reported.
- Expanding retrospective selection: choose the maximum of the minimum Base/Stress training Sharpe, then examine the chosen candidate's next independent reset run. A cash choice is possible if no positive active training path. Not a stitched, tradable switching strategy.
- CSCV/PBO: eight equal contiguous blocks, 70 splits; rank the in-sample winner out of sample, average ties, report strictly below and at/below median. Show all, distinct and active-distinct path sensitivities. Flat cash rank = 0, undefined Sharpe for DSR. Active-only filtering uses full history and is diagnostic.
- DSR: daily Sharpe, observed trial variance, skew and raw kurtosis, nominal trial count of twice the cohort configurations (both cost cases). Approximate; correlated trials, serial dependence, and all unrecorded past experiments cannot be fully corrected.
- Circular block bootstrap 2,000 draws at 10/20/60 days, shared indices across candidates. Report pointwise 95% intervals and a conservative unstudentized simultaneous one-sided 95% lower bound for mean annual log excess return within each cohort/case/reference/block length. References: cash and no-cost perpetual price (not an executable spot or futures benchmark). No global simultaneous coverage is claimed.
- Illustrative retrospective gate (chosen after previous research): both cases active and profitable, at least 20 fills, no liquidation, drawdown <=30%, every disjoint reset period active and positive in both cases with no liquidation, DSR >=0.95 in both cases, all simultaneous bootstrap lower bounds positive, raw benchmark available. Fills are not independent trades. Prospective approval is deliberately always empty; even a passing historical candidate requires a frozen new-data test.

References: Bailey & Lopez de Prado, *The Deflated Sharpe Ratio* (2014), https://www.davidhbailey.com/dhbpapers/deflated-sharpe.pdf ; Bailey et al., *The Probability of Backtest Overfitting* (2017), https://www.davidhbailey.com/dhbpapers/backtest-prob.pdf . The block bootstrap and walk-forward are retrospective diagnostics, not evidence of future returns.
