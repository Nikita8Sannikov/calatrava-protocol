import { setTimeout as sleep } from 'node:timers/promises';
import { config } from './config.js';
import type { Market } from './bybit.js';

export type Decision = { action: 'BUY' | 'SELL' | 'HOLD'; reason: string };
export type Provider = 'groq' | 'cerebras';
export function parseProvider(value: string): Provider {
  if (value !== 'groq' && value !== 'cerebras') throw new Error('Provider must be groq or cerebras');
  return value;
}
export function modelFor(provider: Provider) {
  return provider === 'groq' ? config.model : 'gpt-oss-120b';
}
export function checkProvider(provider: Provider) {
  const key = provider === 'groq' ? config.groqKey : process.env.CEREBRAS_API_KEY?.trim();
  if (!key) throw new Error(`Missing ${provider.toUpperCase()}_API_KEY in .env`);
  return key;
}
async function fetchWithRetry(url: string, options: RequestInit, provider: Provider): Promise<Response> {
  for (let attempt = 0; ; attempt++) {
    const res = await fetch(url, { ...options, signal: AbortSignal.timeout(45_000) });
    if (res.status !== 429) return res;
    const body = await res.text();
    const raw = res.headers.get('retry-after');
    const seconds = raw === null ? 60 : Number(raw);
    const wait = Number.isFinite(seconds) && seconds >= 0 ? seconds + 1 : 60;
    const dailyLimit = /per day|\b(TPD|RPD)\b|daily|quota exhausted|insufficient.credit/i.test(body);
    if (attempt >= 5 || dailyLimit || wait > 120) throw new Error(`${provider} HTTP 429: ${body}`);
    console.log(`${provider} rate limit. Retrying in ${wait}s...`);
    await sleep(wait * 1000);
  }
}

export async function decide(market: Market, portfolio: { cash: number; btc: number }, provider: Provider = 'groq'): Promise<Decision> {
  const key = checkProvider(provider);
  const url = provider === 'groq' ? 'https://api.groq.com/openai/v1/chat/completions' : 'https://api.cerebras.ai/v1/chat/completions';
  const res = await fetchWithRetry(url, {
    method: 'POST',
    headers: { Authorization: `Bearer ${key}`, 'Content-Type': 'application/json' },
    redirect: 'error',
    body: JSON.stringify({
      model: modelFor(provider),
      reasoning_effort: 'low',
      max_completion_tokens: 700,
      response_format: { type: 'json_object' },
      messages: [
        { role: 'system', content: 'You are a BTC/USDT spot trading agent in a demo-only experiment. Aim to improve risk-adjusted portfolio return over 30 days after fees. No leverage or short selling. BUY spends at most 10 USDT, SELL sells the tracked BTC position, HOLD does nothing. Only use supplied data; no news access. Do not trade for the sake of trading. Return JSON with action (BUY, SELL or HOLD) and a short reason in Russian.' },
        { role: 'user', content: JSON.stringify({ ...market, candleFields: ['timestamp', 'open', 'high', 'low', 'close', 'volume'], portfolio }) },
      ],
    }),
  }, provider);
  if (!res.ok) throw new Error(`${provider} HTTP ${res.status}: ${await res.text()}`);
  const data = await res.json() as { choices: { message: { content: string | null } }[] };
  const text = data.choices[0]?.message.content;
  if (!text) throw new Error('Empty AI response');
  const value = JSON.parse(text) as Partial<Decision>;
  if (!value || !['BUY', 'SELL', 'HOLD'].includes(value.action ?? '') || typeof value.reason !== 'string') throw new Error('Invalid AI decision');
  return { action: value.action!, reason: value.reason.slice(0, 500) };
}
