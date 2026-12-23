import { config } from './config.js';
import type { Market } from './bybit.js';
import { setTimeout as sleep } from 'node:timers/promises';

export type Decision = { action: 'BUY' | 'SELL' | 'HOLD'; reason: string };

async function fetchWithRetry(
  url: string,
  options: RequestInit
): Promise<Response> {
  const maxRetries = 5;

  for (let attempt = 0; ; attempt++) {
    const res = await fetch(url, {
      ...options,
      signal: AbortSignal.timeout(45_000),
    });

    if (res.status !== 429) return res;

    const body = await res.text();
    const raw = res.headers.get('retry-after');
    const seconds = raw === null ? 60 : Number(raw);
    const wait = Number.isFinite(seconds) && seconds >= 0
      ? seconds + 1
      : 60;

    const dailyLimit = /per day|\b(TPD|RPD)\b/i.test(body);

    if (attempt >= maxRetries || dailyLimit || wait > 120) {
      throw new Error(`Groq HTTP 429: ${body}`);
    }

    console.log(
      `Groq rate limit. Retrying in ${wait}s...`
    );

    await sleep(wait * 1000);
  }
}

export async function decide(market: Market, portfolio: { cash: number; btc: number }): Promise<Decision> {
  const res = await fetchWithRetry('https://api.groq.com/openai/v1/chat/completions', {
    method: 'POST',
    headers: { Authorization: `Bearer ${config.groqKey}`, 'Content-Type': 'application/json' },
    signal: AbortSignal.timeout(45_000), redirect: 'error',
    body: JSON.stringify({
      model: config.model,
      reasoning_effort: 'low',
      max_completion_tokens: 700,
      response_format: { type: 'json_object' },
      messages: [
        { role: 'system', content: 'You are a BTC/USDT spot trading agent in a demo-only experiment. Aim to improve risk-adjusted portfolio return over 30 days after fees. No leverage or short selling. BUY spends at most 10 USDT, SELL sells the tracked BTC position, HOLD does nothing. Only use supplied data; no news access. Do not trade for the sake of trading. Return JSON with action (BUY, SELL or HOLD) and a short reason in Russian.' },
        { role: 'user', content: JSON.stringify({ ...market, candleFields: ['timestamp', 'open', 'high', 'low', 'close', 'volume'], portfolio }) },
      ],
    }),
  });
 if (!res.ok) {
  const body = await res.text();
  const retryAfter = res.headers.get('retry-after');

  throw new Error(
    `Groq HTTP ${res.status}: ${body}. Retry after: ${retryAfter}s`
  );
}
  const data = await res.json() as { choices: { message: { content: string | null } }[] };
  const text = data.choices[0]?.message.content;
  if (!text) throw new Error('Empty AI response');
  const value = JSON.parse(text) as Partial<Decision>;
  if (!value || !['BUY', 'SELL', 'HOLD'].includes(value.action ?? '') || typeof value.reason !== 'string') throw new Error('Invalid AI decision');
  return { action: value.action!, reason: value.reason.slice(0, 500) };
}
