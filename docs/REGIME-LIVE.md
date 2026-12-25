# v0.21 — EMA paper tournament cohort

The hourly Groq/Kraken tournament now has an independent `state.regime` cohort with crossEMA50_200, priceEMA50Band, volatilityEMA50, holdBTC and holdUSDT. All begin with 0.0011 BTC at the same first successful market snapshot. No orders or balances on a real exchange are used; no additional LLM requests. Existing settings/version and other cohorts are unchanged; older state files without `regime` are accepted.

Signals and daily feature formulas are shared with the historical simulator. Daily OHLC uses public Kraken XBTUSDT and excludes the unfinished candle. Closed days are persisted and appended instead of reseeding a rolling EMA each day. Missing/stale/revised data stops the cohort for that step without resetting any portfolio. The cohort retries on the next available hourly run; other cohorts continue. No historical fills are fabricated. `decisionDelayMinutes` and `missedDays` are logged. A late run executes at the observed shared ticker, not the historical midnight open. Hourly marks are less frequent than 15-minute backtest marks. Initial EMA seeds, market venue and actual quoted spread/order limits may differ from historical inputs. Current-day strategy target is evaluated only on the first successful snapshot per UTC day, starting with BTC; a missed day is not replayed. Compare against controls in the same cohort, not against older cohorts with different start times. The parent tournament's existing duration limit still applies.

Validate locally before commit:

```sh
npm run typecheck
node --import tsx --test src/*.test.ts
```

The six added tests use synthetic closes and simulated fills. The full cloud run and actual Kraken response must be verified separately. No changes to workflows or cloud data are included in this patch.
