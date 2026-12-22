import { config } from './config.js';
import type { Market } from './bybit.js';

export type Decision = { action: 'BUY' | 'SELL' | 'HOLD'; reason: string };

export async function decide(market: Market, portfolio: { cash: number; btc: number }): Promise<Decision> {
  const res = await fetch('https://api.groq.com/openai/v1/chat/completions', {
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
  if (!res.ok) throw new Error(`Groq HTTP ${res.status}`);
  const data = await res.json() as { choices: { message: { content: string | null } }[] };
  const text = data.choices[0]?.message.content;
  if (!text) throw new Error('Empty AI response');
  const value = JSON.parse(text) as Partial<Decision>;
  if (!value || !['BUY', 'SELL', 'HOLD'].includes(value.action ?? '') || typeof value.reason !== 'string') throw new Error('Invalid AI decision');
  return { action: value.action!, reason: value.reason.slice(0, 500) };
}
