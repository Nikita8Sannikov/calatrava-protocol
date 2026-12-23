import { existsSync, readFileSync } from 'node:fs';
import type { Market } from './bybit.js';

export type MemoryEntry = {
  at: string; action: 'BUY' | 'SELL' | 'HOLD'; symbol: string | null;
  reason?: string; outcome: string; cashAfter?: number;
  executionPrice?: number; quantity?: number; valueUSDT?: number;
};
export type TradeMemory = { recent: (MemoryEntry & { priceChangeSinceBuyPct?: number })[] };
export function tradeMemory(entries: MemoryEntry[], markets: Record<string, Market>): TradeMemory {
  return { recent: entries.slice(-8).map(e => {
    const price = e.symbol ? markets[e.symbol]?.price : undefined;
    return { ...e, ...(e.action === 'BUY' && e.executionPrice && price !== undefined && e.quantity && e.quantity > 0 ? {
      priceChangeSinceBuyPct: Number(((price / e.executionPrice - 1) * 100).toFixed(4)),
    } : {}) };
  }) };
}

// Only confirmed fills are described as executions. Incomplete logs cannot establish cost basis.
export function readDemoMemory(path: string): MemoryEntry[] {
  if (!existsSync(path)) return [];
  const entries: MemoryEntry[] = [];
  for (const line of readFileSync(path, 'utf8').split('\n')) {
    if (!line.trim()) continue;
    let e: any;
    try { e = JSON.parse(line); } catch { continue; }
    if (!e || typeof e.at !== 'string') continue;
    if (e.type === 'decision' && ['BUY','SELL','HOLD'].includes(e.action)) {
      entries.push({ at: e.at, action: e.action, symbol: e.symbol ?? null, reason: String(e.reason ?? '').slice(0,200), outcome: e.action === 'HOLD' ? 'HOLD' : 'decision only; execution not implied' });
    } else if (e.type === 'fill' && ['BUY','SELL'].includes(e.side) && typeof e.symbol === 'string' && Number.isFinite(e.qty) && Number.isFinite(e.value) && e.qty > 0 && e.value > 0) {
      entries.push({ at: e.at, action: e.side, symbol: e.symbol, outcome: `confirmed execution: ${String(e.status)}`, executionPrice: e.value/e.qty, quantity:e.qty, valueUSDT:e.value, cashAfter:e.cash });
    } else if (e.type === 'skipped' || e.type === 'rejected') {
      const last = entries.at(-1);
      if (last && last.symbol === e.symbol && last.outcome === 'decision only; execution not implied') last.outcome = String(e.type);
    }
  }
  return entries;
}
