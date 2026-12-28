# v0.38 — Quant optimization (offline)

The last research sprint is restricted to material gaps: Quant parameter search and risk, then USD-first AI with a separate experiment if justified. This module does not alter any running cohort, use a trading API, or choose a live winner. It reuses the local v1 BTCUSDT/ETHUSDT/SOLUSDT history and existing Optuna dependencies.

```sh
python -m unittest discover -s research-lab -p 'test_optimize_quant.py' -v
python research-lab/optimize_quant.py --trials 100
```

Use `python3` instead if needed, with the existing research virtual environment active. If Optuna is missing, install `research-lab/requirements-optuna.txt` in that environment. Output `backtests/quant-optuna-v1` must not exist; use `--out backtests/quant-optuna-other` to run another experiment. Do not commit data outputs.

## Model

* Three aligned assets, 15-minute bars, 32 closed bars per hourly decision at :15 UTC. The actual legacy Kraken run is usually around :18, so use of :15 open is an approximation, not exact cloud reproduction. RSI14 uses Wilder smoothing, EMA seeded from first of 32 closes; 8 significant digits as in the TypeScript indicators. Breakout uses previous highs excluding the signal candle. No future closes; terminal open is used only to mark equity.
* Original Mean Reversion: RSI <=30 and last close-to-close move <=-1%; exit RSI >=55. Original Momentum: close above previous 12-bar high and EMA21; exit below EMA21. Exits before entries, same asset ordering/tie behavior and executable holdings test as `src/quant.ts`. One order per hourly observation, no averaging into executable positions. Original buys up to 10 USDT including fee, sells whole rounded position. Initial holding 0.0011 BTC each, including controls. Cash converts at first observation. No forced terminal sale.
* Search: Mean Reversion entry RSI 15–40, exit RSI 45–75, decline 0.5–3%; Momentum breakout 4–30 bars, EMA 9–30. Optional stop/take/trailing 2–20%, one risk overlay at a time; first reference is initial mark for already owned BTC, subsequent entry reference is quantity-weighted fill price. Risk exit based on latest completed 15m close but only checked at hourly decisions, no intrabar guarantee. Risk takes priority over normal exits; if several trigger, use BTC, ETH, SOL order. No same-hour reentry; later normal signals can enter again. Minimum-size dust may be unexecutable, including on risk exits. No invented fills. Optional per-order buy budget 10–80% of current equity instead of 10 USDT, capped by cash. This is not an aggregate portfolio exposure cap or volatility target. No borrowing or leverage.
* Fees 0.1%, slip 0.05%, modeled half spread 0.01%, min notional 1 USDT; combined stress 0.2%, 0.1%, 0.05%, 5 USDT. Common precision 1e-8 base, 1e-6 quote; actual market-specific Kraken precision/minimum and spread can differ. Drawdown sampled hourly before/after trades plus terminal mark, not continuous.

## Selection and evaluation

Two stages, each with both families and a baseline enqueued as the first Optuna trial. Default 100 trials per family per stage (400 total). Stage 1 selects using only 2024, then evaluates 2025. Stage 2 selects using independent 2024 and 2025 windows, then evaluates frozen candidates on H1 and H2 2026 (end exclusive Dec 24). Separate capped training data object for each stage; latest training terminal open is visible but next decision is at least 15 minutes later. Score is mean over training windows and both cost cases of `log(final/initial) - 0.5 * maxDrawdownFraction`. The 0.5 penalty is a research assumption, not an empirically optimal weight. Every period starts independently at the first sampled open, not a continuous equity history. Parameters are frozen and written before evaluation. All trials and both cost results are saved. Compare matched original and both passive benchmarks per period. No requirement that a winner exists; no tuning after seeing test output. Prior project research already viewed these calendar periods, so later tests are chronological holdouts for this run, not untouched market evidence. Live deployment needs a separate decision.

## Verification

Tests cover seeded indicators, exact window alignment and future exclusion, original exit ordering and no averaging, fraction sizing, stop/take/trailing, minimums and non-mutating screening, passive fees and terminal marking, loader/gaps, objective, and actual short Optuna run on synthetic candles. Historical input on user's computer is not included and must be checked on first run. If a gap or missing asset is reported, do not silently fill it.
