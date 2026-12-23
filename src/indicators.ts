// Indicators based exclusively on closed 15-minute candles, oldest first.
// EMA/MACD are seeded with the first close; 32 candles give limited warm-up.
function ema(values: number[], period: number): number[] {
  const alpha = 2 / (period + 1);
  let value = values[0];
  return values.map((v, i) => i === 0 ? value : (value = v * alpha + value * (1 - alpha)));
}
function rsi(values: number[], period = 14): number | null {
  if (values.length <= period) return null;
  let gain = 0, loss = 0;
  for (let i = 1; i <= period; i++) {
    const d = values[i] - values[i - 1];
    gain += Math.max(0, d); loss += Math.max(0, -d);
  }
  gain /= period; loss /= period;
  for (let i = period + 1; i < values.length; i++) {
    const d = values[i] - values[i - 1];
    gain = (gain * (period - 1) + Math.max(0, d)) / period;
    loss = (loss * (period - 1) + Math.max(0, -d)) / period;
  }
  if (gain === 0 && loss === 0) return 50;
  return loss === 0 ? 100 : 100 - 100 / (1 + gain / loss);
}
const round = (n: number) => Number(n.toPrecision(8));
export function indicators(candles: number[][]) {
  if (candles.length < 26 || candles.some((c, i) => c.length < 6 || c.some(x => !Number.isFinite(x)) || c[4] <= 0 || (i > 0 && c[0] - candles[i - 1][0] !== 900_000))) throw new Error('Insufficient or invalid closed candles for indicators');
  const closes = candles.map(c => c[4]);
  const last = (xs: number[]) => xs[xs.length - 1];
  const fast = ema(closes, 12), slow = ema(closes, 26);
  const macd = fast.map((v, i) => v - slow[i]);
  const signal = ema(macd, 9);
  const r = rsi(closes);
  return { candleCount: closes.length, rsi14: r === null ? null : round(r), ema9: round(last(ema(closes, 9))), ema21: round(last(ema(closes, 21))), macd12_26: round(last(macd)), macdSignal9: round(last(signal)), macdHistogram: round(last(macd) - last(signal)), change4hPct: closes.length >= 17 ? round((last(closes) / closes[closes.length - 17] - 1) * 100) : null };
}
