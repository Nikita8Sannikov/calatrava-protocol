# v1.0 research branches — ETH Shadow and Market Neutral Carry

Additive, public data only. No private API, exchange orders, or changes to existing spot/futures engines. Requires v0.9 closeout (`futures-lab/selection-lock-v0.9.json`) and the same frozen v0.7 perpetual datasets. Use Python 3 with NumPy, on macOS/Linux (shadow uses `fcntl`). All accounts are virtual. No strategy has passed the v0.9 screen.

## 1. ETH Shadow

```sh
python futures-lab/shadow_arena.py
```

First execution records an immutable prospective experiment start at the next UTC midnight, local timestamp, frozen input and code SHA-256, and two $50 virtual ETH Turtle portfolios (each in base and stress). S1 filtered and unfiltered, long/short, 2% equity per N, one unit. Existing v0.4 sizing, 5x isolated margin convention, cap and costs remain frozen. 2% per N is not a 2% maximum loss. No re-selection. No trading before the registered start. Prestart prices initialize indicators/filter only.

Repeat the command after completed UTC days. The first observation is possible after the first full research day plus one 15-minute terminal candle and one-minute publication buffer. Every invocation is idempotent within the same completed day. Extends the frozen ETH trade/mark/funding datasets with public read-only API calls; caches pages and uses immutable extension generations, atomically publishes state. An OS lock prevents concurrent invocations. A source/code mismatch fails closed. The state is local at `backtests/futures-shadow-v10/state.json`; preserve the entire directory. No auto scheduler or remote state storage is installed. If desired schedule this command locally while computer is awake; not guaranteed to run when asleep.

This is prospectively registered **delayed closed-bar replay**, not live executable quotes, demo order execution or continuous forward monitoring. If a day was missed, later replay reconstructs hypothetical trades, with observation timestamps and `daysSincePrior` visible; do not claim actual fills. Terminal equity uses next-day opening prices as in v0.4. Subsequent daily curves may use prior day's close instead of prior report's terminal open, but prior observations remain recorded. Assumed fees, slippage, tick and margin constraints frozen from v0.9 history; current changes to venue rules are not automatically applied. A future observed result does not itself override statistical admission or authorize real trading. Benchmark cash and no-cost ETH price proxy.

## 2. Market Neutral Lab — perpetual funding carry

```sh
python futures-lab/download_neutral_spot.py
python futures-lab/neutral_engine.py
```

Download BTC/ETH/SOL spot 15m candles (2023-01-01 to 2026-12-24 00:15 UTC exclusive). Reuse existing trade/mark/funding data and verify v0.9 perpetual hashes. Spot cache separate from linear history. Report `backtests/futures-neutral-v10.json` and `backtests/futures-neutral-v10.summary.json`.

Fixed matrix: BTC/ETH/SOL independently; initial $50 and $500 diagnostic; 75% or 90% budget for both legs together; 4 entry policies: always, positive sum of settled funding over prior 7 days, positive over prior 30 days, annualized prior 30-day sum >5%. 5 historical periods, base and stress = 480 runs. Daily decisions using prior settled rates only; no entry funding at decision timestamp. Position stays open until signal changes; no rebalance until closing. Spot long + exactly equal quantity perpetual short at 1x isolated leverage; common lot grid, both minimums checked, never round up. No spot borrowing or negative funding reverse carry. Cash reserve not committed on entry. On funding debit use available cash then isolated margin. If mark triggers liquidation, model full short margin loss and conservatively sell spot; stop trading that path. No artificial guarantee of neutral return or liquidation immunity. Cash and no-cost spot price benchmarks. Marking includes estimated closing fees and slippage; adverse spot low and futures high sampled conservatively, may not occur simultaneously. Hence DD is a pessimistic sampled estimate, not an observed exact path. Terminal positions valued, not forced closed except liquidation. No new perpetual data required.

Cost assumptions: existing base/stress futures fee/slippage/MM, spot quote-fee assumption 0.1%/0.2%, shared slippage rates, stress funding debit 2 bps per event. Actual fees may be charged in base coin; exact real matched quantities, leg execution, margin tiers, spot price ticks, dust/minimum exit, latency, transfer and historical exchange rules are not modeled. Current spot lot metadata as snapshot only. No dated futures expiry basis, borrowing, exchange failures or statistical arbitrage in this module. Perpetual funding varies and can reverse. 1x isolated short can still liquidate. Scope chosen after v0.9; no pristine holdout, no approval from this research.

References: Bybit public Kline API https://bybit-exchange.github.io/docs/v5/market/kline ; Mark Kline https://bybit-exchange.github.io/docs/v5/market/mark-kline ; Funding history https://bybit-exchange.github.io/docs/v5/market/history-fund-rate ; BIS working paper 1087, Crypto carry https://www.bis.org/publications/working-paper-1087-crypto-carry (economic mechanism, not validation of our strategy).

Tests: `python -m unittest discover -s futures-lab -p 'test_*.py' -v`. Synthetic tests do not establish actual API availability or historical performance. No live data fetch performed by the author.
