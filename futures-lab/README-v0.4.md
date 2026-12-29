# Calatrava Futures Lab v0.4 — Turtle Engine

Offline research only, no exchange orders or API keys. Additive release; v0.1–v0.3 remain unchanged. Requires existing v0.2/v0.3 files and numpy.

```sh
python -m unittest discover -s futures-lab -p 'test_*.py' -v
python futures-lab/turtle_engine.py
```

Input: `backtests/bybit-futures-v02/bybit-linear-btcusdt.json` (same validated 15-minute history, no download needed). Output: `backtests/futures-turtle-v04.json`, with daily net liquidation equity series and metadata for later statistical work.

## Rules and experimental choices

Source: Curtis Faith, *Way of the Turtle*, appendix Original Turtle Trading Rules; https://studylib.net/doc/28137935/way-of-the-turtle . A BTC-only adaptation, not a faithful replication of the original diversified futures portfolio.

- Wilder 20-day N (ATR, seed = average of first 20 true ranges), updated from closed UTC days. Prior 20/55-day entry and 10/20-day exit channels. Breakout one assumed tick beyond channel, gap fills at open, plus adverse slippage. System 1 filter uses a separate hypothetical 20/10 breakout tracker starting in warmup, irrespective of real fills or direction; previous gross winner skips 20-day entry in favor of 55-day failsafe. System 1 unfiltered isolates the filter effect. System 2 uses 55-day entry and 20-day exit. No partial future bars used for features.
- Per-unit size = equity * riskPerN / N, floored to exchange step; 1% per N is the original rule, 0.5%/2% exploratory sensitivities. Stop 2N from entry, increments of 0.5N from most recent adverse-slippage fill, 1 vs at most 4 total units. N and unit size frozen per campaign; common stop tightened toward latest fill minus/plus 2N. No forced rounding up. Total nominal exposure capped at 2x equity at entry/add decision, not a guarantee of realized exposure or maximum loss. Initial and added units may be clipped to cap or available margin. 5x isolated venue margin from v0.3 kept for comparison (can still liquidate); no cross-margin or margin replenishment beyond inherited funding handling.
- In each bar, mark opening liquidation and settlement funding on existing position first; known gap stop/exit next; then mark adverse liquidation before intrabar trade stop/exit; only then consider adding. A new or added unit may face that same bar's adverse extreme; this intentionally pessimistic approximation can count an extreme that actually preceded the fill. No same-bar reentry; at most one add per 15-minute bar; ambiguous two-sided entries skipped absent a known opening trigger. No entry-bar channel exit, but protective stop/liquidation applied. Shadow filter resolves ambiguity stop-first; no hypothetical transaction costs or pyramiding. These are model choices, not tick-level execution. The original book permits multiple adds per day, not a prescription for intrabar order sequencing.
- Frozen historical assumptions and current rule snapshot sensitivity (not historical rules), Base and Stress from v0.3, funding from actual events plus 2 bps adverse stress surcharge. Fixed tick 0.1 from current snapshot, not verified history. Mark funding approximated at bar open. Reuses v0.3 account accounting; no tier changes/partial liquidation/exchange-specific execution guaranteed. Terminal values include hypothetical exit cost but do not execute final trade.
- $50 and $500 virtual capital, both long-flat and long-short; 3 systems × 2 modes × 3 unit risk settings × 2 pyramid caps × 2 capital sizes × 2 rule profiles × 2 cases × 5 periods = 1,440 runs. 4 reset periods plus overlapping continuous period, not five independent out-of-sample datasets. No parameter search. Daily equity and counts support later v0.6 analysis. Positive results do not establish future profitability.

All 46 previous and 17 new tests passed in author environment on synthetic scenarios. Full historical run requires the user's local downloaded dataset; not included in this archive. Spot and active tournaments remain untouched.
