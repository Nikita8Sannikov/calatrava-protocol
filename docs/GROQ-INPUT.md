# v0.23 — Groq compact observation

Motivation: on the 2026-12-28 07:18 UTC snapshot, 20 of 76 main tournament rounds contained errors; 14 of 23 error entries concerned the Groq daily token limit. The observed TPD limit was 200,000. This release reduces the main two agents' inputs and records real usage before deciding on additional quota controls.

Only the hourly Groq/Kraken paper tournament uses `indicators-compact-v1`. Other providers, demo programs and historical callers retain their existing input format. The model, output allowance (700), paired failure semantics, action validation, fill simulator, budgets, schedule, news acquisition and independent cohorts are unchanged. No new API calls or real orders. The `settings` and state version stay unchanged so existing virtual balances and history are retained.

For each market, the latest eight 15m closed candles are supplied individually, with older candles summarized in chronological OHLCV blocks of eight (three blocks for a 32-candle snapshot). Each block includes its candle count. Only these transmitted OHLCV numbers are rounded to eight significant figures. The full original candles are used for indicators and persisted in tournament history as before. Current market prices, portfolio, trade execution numbers and tournament context remain intact. Up to eight memory entries remain, with reasons capped at 100 characters. All available news items remain, with excerpts capped at 300 characters and URLs omitted from the model input; full original news is still stored in history. Both main agents use the same compression, and only With News receives news.

This is a change in the information available to the model, not a guarantee of unchanged decisions or profitability. Comparisons across the change must recognize that observation format changed. Each new main step stores `aiInput` and `aiUsage`, both optional for old state compatibility. Usage contains requestBytes (serialized request bytes, NOT tokens), and API-reported promptTokens, completionTokens and totalTokens when supplied. Failed HTTP requests have no usage record; successful responses that fail decision parsing may still record usage. No usage is fabricated. `[MAIN AI USAGE]` is emitted to Actions logs. Existing cohort audit fields still report their own usage. Daily Groq 429s are not retried, and their raw response bodies are no longer copied into the main error message.

Tests: five focused tests passed with strict TypeScript compilation in an isolated Node 22 environment using the repository indicator implementation and minimal dependency definitions, with mocked fetch (no real Groq requests). Synthetic realistic-precision fixture: baseline request 12,076 -> 7,481 bytes (-38.1%); with news 15,635 -> 9,189 bytes (-41.2%). Bytes are not actual Groq tokens and the reduction is input-dependent. Full project typecheck and tests are required locally; the complete repository could not be cloned into the isolated environment. `tournament.ts` was modified from the v0.21 archive whose blob hash matches GitHub main and syntax-checked.

```sh
npm run typecheck
node --import tsx --test src/*.test.ts
```

After deployment, compare hourly errors and actual token usage over at least 24–48 hours. This change does not enforce a hard daily token cap and does not establish that 429 errors will disappear. If still limited, use telemetry to size a shared rolling token budget or adjust the inference schedule explicitly, without silently resetting any portfolio. Daily mathematical strategies continue independently of Groq responses.
