# Calatrava Futures Lab — research closeout v1.5

Date: 2026-12-30. Scope: historical Futures research and status of the registered Shadow experiment, not a live Spot audit.

## Decision

No Futures strategy qualifies for real-money trading or the approved Futures Demo Arena under the existing criteria. Freeze these experiments; preserve the two registered ETH Turtle Shadow systems for prospective research only. Do not reset their start, state, or parameters. No additional parameter sweep on the same data is authorized by this record. This is a research record, not an executable safety gate.

## Run accounting

17,284 historical runs including repeated scenarios, diagnostic controls and 280 v0.2 replays. This is not a count of independent hypotheses, observations or unique strategies. The three statistical audits evaluated 452, 664 and 48 configuration entries respectively (1,164 total entries, overlaps possible), with zero retrospective passes and zero prospective approvals in all three. v1.5 was not statistically screened; it failed the earlier profitability criterion.

| Research | Outcome |
|---|---|
| BTC directional v0.1–v0.6 | No statistically qualified configuration. Minimum order size is binding for small accounts. |
| Multi-asset v0.7–v0.9 | ETH/SOL improve trade granularity. No statistical pass. ETH Turtle filtered/unfiltered retained for prospective observation. |
| Shared portfolio v0.8 | Lower drawdowns in some cases, no robust multi-asset winner. Simulator parity with v0.7 not universal. |
| Perpetual funding carry v1.0–v1.1 | Margin guard reduced observed liquidations; profit sensitive to funding and costs. |
| Pairs v1.2–v1.3 | Some positive histories; no statistical pass. ETH/SOL 90d z=2.5 gross=.75 has only three openings in continuous history. |
| Dated carry v1.4–v1.5 | No active stress run profitable. No liquidation observed; no evidence of viable net edge in this tested policy. |

## Dated v1.5 results

269 contracts; 672 trade and 672 mark bars per contract validated by user's download log. 384 runs; 156 software tests passed in user log. Continuous period starts March 14, 2025 and ends before December 24, 2026. 48 configurations: 20 active in each scenario, four profitable in base (all SOL $50), zero in stress. Across all four periods: 49 active base runs (8 positive), 49 active stress runs (0 positive), no liquidations. Inactive runs are not profitable.

Best base configuration: SOL, $50, 90% allocation, 0.3% minimum basis, three openings: $50.11187586 base versus $49.72170075 stress. Best active stress at $50: SOL 75%, 0.5% basis, one opening, $49.92427410. Best active stress at $500: BTC 90%, 0.3% basis, one opening, $499.28022848. Best per scenario does not necessarily identify the same configuration. Full per-contract cycles and raw candles not supplied with the v1.5 summary; no new backtest or independent replay performed.

The experiment tests one entry opportunity near seven days to expiry, with previous-bar signal and liquidity proxy. It does not rule out other maturities, intraday signals, or exchanges. Catalog completeness, historical margin and fee schedules, order-book liquidity and execution are unverified. Base and stress may have different trade sequences. No independent future data were tested by these retrospective runs.

## Next actions

1. Preserve local reports/caches, checksums, and source. Keep real funds disconnected from these research strategies.
2. Observe existing ETH Shadow registration on new data. First eligible observation 2027-01-01 after 00:16 UTC (01:16 Serbia), subject to available API data. Current Shadow uses local CLI, daily replay and terminal valuation, not actual order fills. Automation is not yet verified; preserve frozen state and code if automating.
3. Audit the separate Spot tournament against cash and passive BTC with net costs, actual samples/missed slots, model errors, and decision cohorts. Verify Groq v0.24 deployment and actual usage before drawing conclusions. No claims about current Spot runtime are made here.
4. Only consider new hypotheses with predeclared economics and genuinely new validation data. Review fees, minimum orders and strategy feasibility before implementing another simulator.

`research-closeout-v15.json` records decisions and SHA-256 of uploaded report bytes (not necessarily identical to canonical local files if copy formatting changed). Historical run counts are the previously recorded experiment counts; no independent replay of all 17,284 runs was performed. Software tests are not proof of profitability.
