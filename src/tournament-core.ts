import type { Market } from './bybit.js';
import type { MemoryEntry } from './trade-memory.js';
import type { MultiDecision } from './ai.js';

export const symbols = ['BTCUSDT', 'ETHUSDT', 'SOLUSDT'] as const;
export type Symbol = typeof symbols[number];
export const names = ['baseline', 'withNews', 'buyAndHold', 'cash'] as const;
export type Name = typeof names[number];
export type Markets = Record<Symbol, Market>;
export type Rules = Record<Symbol, { basePrecision: string; quotePrecision: string; minOrderAmt: string; minBaseQty?: string }>;
export const INITIAL_BTC = 0.0011, STAKE = 10, FEE = 0.001, SLIPPAGE = 0.0005;
export type Portfolio = {
  cash: number; positions: Record<Symbol, number>; peak: number; maxDrawdownPct: number;
  peakBTC: number; maxDrawdownBtcPct: number;
  fees: number; slippageCost: number; buys: number; sells: number; memory: MemoryEntry[];
};
export function newPortfolio(initialPrice: number): Portfolio {
  if (!Number.isFinite(initialPrice) || initialPrice <= 0) throw new Error("Invalid initial BTC price");
  return { cash: 0, positions: { BTCUSDT: INITIAL_BTC, ETHUSDT: 0, SOLUSDT: 0 }, peak: INITIAL_BTC * initialPrice,
    peakBTC: INITIAL_BTC, maxDrawdownBtcPct: 0, maxDrawdownPct: 0, fees: 0, slippageCost: 0, buys: 0, sells: 0, memory: [] };
}
export function view(p: Portfolio, markets: Markets) {
  return { cash: p.cash, positions: Object.fromEntries(symbols.map(s => [s, { quantity: p.positions[s], valueUSDT: p.positions[s] * markets[s].price }])) };
}
export function equity(p: Portfolio, markets: Markets) {
  return p.cash + symbols.reduce((sum, s) => sum + p.positions[s] * markets[s].price, 0);
}
export function mark(p: Portfolio, markets: Markets) {
  const value = equity(p, markets);
  p.peak = Math.max(p.peak, value);
  p.maxDrawdownPct = Math.max(p.maxDrawdownPct, 100 * (1 - value / p.peak));
  const btcValue = value / markets.BTCUSDT.price;
  p.peakBTC = Math.max(p.peakBTC, btcValue);
  p.maxDrawdownBtcPct = Math.max(p.maxDrawdownBtcPct, 100 * (1 - btcValue / p.peakBTC));
  return value;
}
function floorTo(n: number, step: string) {
  const unit = Number(step);
  if (!Number.isFinite(unit) || unit <= 0) throw new Error('Invalid precision');
  return Math.floor(n / unit + 1e-9) * unit;
}
export function execute(p: Portfolio, d: MultiDecision, markets: Markets, rules: Rules, at: string, budget = STAKE) {
  const entry: MemoryEntry = { at, action: d.action, symbol: d.symbol, reason: d.reason.slice(0, 200), outcome: 'HOLD', cashAfter: p.cash };
  if (d.action !== 'HOLD') {
    if (!d.symbol || !symbols.includes(d.symbol as Symbol)) throw new Error('Invalid order symbol');
    const s = d.symbol as Symbol, m = markets[s], r = rules[s];
    const price = d.action === 'BUY' ? m.ask * (1 + SLIPPAGE) : m.bid * (1 - SLIPPAGE);
    // Fees are simulated in quote currency. Buy budget includes the fee.
    const qty = d.action === 'BUY'
      ? floorTo(floorTo(Math.min(p.cash, budget) / (1 + FEE), r.quotePrecision) / price, r.basePrecision)
      : floorTo(p.positions[s], r.basePrecision);
    const value = qty * price, fee = value * FEE;
    if (qty <= 0 || qty < Number(r.minBaseQty ?? 0) || value < Number(r.minOrderAmt) || (d.action === 'BUY' && value + fee > p.cash + 1e-9)) {
      entry.outcome = 'skipped: insufficient cash/position or minimum order';
    } else {
      if (d.action === 'BUY') {
        p.cash = Math.max(0, p.cash - value - fee); p.positions[s] += qty; p.buys++;
      } else {
        p.cash += value - fee; p.positions[s] = Math.max(0, p.positions[s] - qty); p.sells++;
      }
      p.fees += fee;
      p.slippageCost += qty * Math.abs(price - (d.action === 'BUY' ? m.ask : m.bid));
      Object.assign(entry, { outcome: 'simulated fill', executionPrice: price, quantity: qty, valueUSDT: value, cashAfter: p.cash });
    }
  }
  p.memory = [...p.memory, entry].slice(-8);
  return entry;
}
