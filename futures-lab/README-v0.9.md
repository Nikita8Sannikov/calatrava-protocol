# Futures v0.9 — Multi-asset statistical selection

Offline research, no API calls, no orders, no new historical simulations.

From the project root:

```sh
python -m unittest discover -s futures-lab -p 'test_*.py' -v
python futures-lab/multi_statistical_selection.py
```

Requires the FULL reports produced by v0.7 and v0.8 (not the compact summaries):

- `backtests/futures-multi-v07/BTCUSDT.json`
- `backtests/futures-multi-v07/ETHUSDT.json`
- `backtests/futures-multi-v07/SOLUSDT.json`
- `backtests/futures-portfolio-v08.json`

Output: `backtests/futures-multi-statistical-v09.json` (atomic write). `--dir` and `--out` override paths. No need to download data again. Preserve previous reports.

## Scope

468 independent-market configurations from v0.7 and 196 portfolio configurations from v0.8, 664 total nominal candidates, 332 per capital ($50/$500). Two cost scenarios and five windows, 6,640 existing results. The complete matrix, matching input hashes, daily timestamps, final values and single-market benchmark terminal returns are checked. Raw historical candles are not re-read. Report byte hashes are recorded.

The original v0.6 eligibility thresholds remain: active and profitable, no liquidation in both scenarios; full-period maximum drawdown <=30% and >=20 executions per scenario; active, positive and liquidation-free in each reset period; DSR >=0.95 in both; positive simultaneous bootstrap lower bounds for both references, both scenarios, all three block lengths. The new simultaneous bootstrap family is broader: all log-valid candidates, two scenarios and both references within each capital, separately for 10/20/60-day blocks, 2,000 replicates. Shared date sampling preserves co-movement. Benchmarks are cash and the matching basket's fixed-start equal-weight price-only proxy (no fees, funding or order constraints). These are reference curves, not executable spot simulations.

PBO/CSCV uses 8 contiguous blocks, 70 splits, all, distinct and active-distinct daily return curves. Walk-forward uses past continuous return Sharpe (minimum across cost scenarios), then reads the next independent reset run. It is not a switching account. DSR uses daily Sharpe and observed cross-trial variance, nominal trial count 664 per capital (including both scenarios), plus a diagnostic sensitivity adding 904 nominal prior v0.6 scenario trials, with the current panel's dispersion. That is not a full all-research DSR. Prior sensitivity is separately reported, not an admission gate. Correlated trials and serial dependence remain limitations. Flat returns are ranked at zero; no DSR is estimated for them. Invalid continuous equity paths are disqualified and reported. Zero-equity paths cannot pass log bootstrap. Duplicate paired daily return curves rounded to 12 decimal places are identified and retained in nominal trial counts. Duplicate configurations do not establish independent evidence.

## Interpretation

All dates and strategy designs have already been examined; this is retrospective, not independent validation. v0.7 and v0.8 execution/risk accounting differ; do not silently assume identical outcomes. Some differences can be due to fill/margin/risk and intrabar rules; no exact attribution is claimed. Historical exchange rules are unverified. No loosening of gates to select a winner. `prospectiveApproved` is always empty. Even retrospective passes are only candidates for separate frozen forward paper testing; no real trades. Spot and previous engines are untouched.

v0.8 supplied summary: 196 nominal candidates, 100 continuous positive in both scenarios with activity and no liquidation; 41 meet primary filter; 5 meet all-period filter; 3 meet both. All 3 are ETH single-market Turtle S1 2% per N, one unit. v0.7 includes 8 candidates meeting both filters, three repeated configurations in v0.8. Actual statistical outcome remains unknown until full reports are evaluated.
