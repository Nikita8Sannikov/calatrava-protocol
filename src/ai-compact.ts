import { indicators } from './indicators.js';
import type { Market } from './bybit.js';
import type { NewsContext } from './ai.js';
import type { TradeMemory } from './trade-memory.js';

export const COMPACT_INPUT = 'indicators-compact-v1' as const;
// Only the model's observation is compressed. Portfolio, execution and stored candles are untouched.
const rounded = (v: number) => Number(v.toPrecision(8));
function ohlcv(rows: number[][]) {
  return [rows[0][1], Math.max(...rows.map(c => c[2])), Math.min(...rows.map(c => c[3])), rows.at(-1)![4], rows.reduce((n, c) => n + c[5], 0)].map(rounded);
}
export function compactMarkets(markets: Record<string, Market>) {
  return Object.fromEntries(Object.entries(markets).map(([symbol, m]) => {
    const full = m.candles;
    const computed = indicators(full); // Never compute indicators on compressed rows.
    const old = full.slice(0, -8), olderBlocks: number[][] = [];
    // Preserve older OHLC/volume in chronological blocks of up to 8 candles.
    for (let i = 0; i < old.length; i += 8) {
      const block = old.slice(i, i + 8);
      olderBlocks.push([block.length, ...ohlcv(block)]);
    }
    return [symbol, { price: m.price, olderBlocks, recent15m: full.slice(-8).map(c => c.slice(1, 6).map(rounded)), indicators: computed }] as const;
  }));
}
export function compactMemory(memory: TradeMemory): TradeMemory {
  return { recent: memory.recent.map(e => ({ ...e, ...(e.reason === undefined ? {} : { reason: e.reason.slice(0, 100) }) })) };
}
export function compactNews(news: NewsContext) {
  return { fetchedAt: news.fetchedAt, status: news.status, items: news.items.map(e => ({ title: e.title, published_date: e.published_date, score: e.score, content: e.content.slice(0, 300) })) };
}
