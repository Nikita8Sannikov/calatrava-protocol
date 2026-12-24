function required(name: string): string {
  const value = process.env[name]?.trim();
  if (!value) throw new Error(`Missing ${name} in .env`);
  return value;
}

export const config = {
  // Deliberately fixed: no live-trading endpoint or environment override.
  bybitUrl: 'https://api-demo.bybit.com',
  get bybitKey() { return required('BYBIT_API_KEY'); },
  get bybitSecret() { return required('BYBIT_API_SECRET'); },
  groqKey: process.env.GROQ_API_KEY?.trim() ?? '',
  model: 'openai/gpt-oss-120b',
  symbol: 'BTCUSDT',
  initialCash: 50,
  maxBuy: 10,
  intervalMs: 15 * 60 * 1000,
  durationMs: 30 * 24 * 60 * 60 * 1000,
} as const;
