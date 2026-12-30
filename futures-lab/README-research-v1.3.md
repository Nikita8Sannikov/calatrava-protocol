# Calatrava Research v1.3 — pairs audit

Offline retrospective audit. No new backtests, no trading, no strategy parameter search.
Requires v1.2 and earlier statistical_selection.py, plus the original full
`backtests/futures-pairs-v12.json` and matching `.summary.json`.

```
python -m unittest discover -s futures-lab -p 'test_*.py' -v
python futures-lab/pairs_audit.py
```

Checks all 480 rows, exact expected data hashes from v1.2, complete configuration
matrix, UTC date ranges, return/final equity and independent summary agreement.
Per capital, evaluates all 24 configurations, including inactive and negative
ones. DSR nominal 48 trials includes both cost cases; this is not a global
multiple-testing correction over the entire project. PBO distinct and active
path diagnostics; circular bootstrap against cash (zero interest) with 2000
repetitions for blocks of 10, 20, 60 days, simultaneous lower bounds across
both scenarios and all log-valid paths per capital and block length. Cash is
a natural reference for a market-neutral hypothesis, not a proof of neutrality.
Walk-forward selects on past continuous curves, evaluates next independent
reset period. Thresholds retained: active, positive net returns, no liquidation,
DD <= 30%, >=20 leg fills in both continuous scenarios, active profitable
no-liquidation reset periods, DSR >= .95 and positive simultaneous cash
bootstrap bounds. Leg fills are not independent pair campaigns. No approval
for prospective demo or real trading. All dates previously inspected.

Report records whether stress outperforms base and whether open counts differ;
this detects unequal paths but cannot establish exactly which trades differ.
No actual fill ledger was provided to the audit, no cointegration conclusion.
No previous files changed. Output: `backtests/futures-pairs-audit-v13.json`.
