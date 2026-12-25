import { DAY, featuresFromClosedDays, getKrakenDailyCloses, targetFor } from './regime-daily.js';
import type { ClosedDay, Daily } from './regime-daily.js';
import { INITIAL_BTC, symbols, newPortfolio, mark, execute } from './tournament-core.js';
import type { Markets, Portfolio, Rules } from './tournament-core.js';
import type { MultiDecision } from './ai.js';

export const regimeNames = ['crossEMA50_200', 'priceEMA50Band', 'volatilityEMA50', 'holdBTC', 'holdUSDT'] as const;
const timingNames = ['crossEMA50_200', 'priceEMA50Band', 'volatilityEMA50'] as const;
type Name = typeof regimeNames[number];
type TimingName = typeof timingNames[number];
const record = <T>(f: (n: Name) => T) => Object.fromEntries(regimeNames.map(n => [n, f(n)])) as Record<Name, T>;
const hold = (reason: string): MultiDecision => ({ action: 'HOLD', symbol: null, reason });
const order = (action: 'BUY' | 'SELL', reason: string): MultiDecision => ({ action, symbol: 'BTCUSDT', reason });
const boundary = (at: number) => Math.floor(at / DAY) * DAY;

function stats(p: Portfolio, m: Markets, initialUSDT: number) {
  const equity = mark(p, m), equityBTC = equity / m.BTCUSDT.price;
  return { equity, equityBTC, pnlPct: 100 * (equity / initialUSDT - 1), pnlBtcPct: 100 * (equityBTC / INITIAL_BTC - 1), cash: p.cash, positions: { ...p.positions }, fees: p.fees, slippageCost: p.slippageCost, buys: p.buys, sells: p.sells, maxDrawdownPct: p.maxDrawdownPct, maxDrawdownBtcPct: p.maxDrawdownBtcPct };
}
export type RegimeStep = {
  slot: number; at: string; decisionDay: number | null; signal: Daily | null;
  decisionDelayMinutes: number | null; missedDays: number;
  decisions: Record<Name, MultiDecision>; outcomes: Record<Name, ReturnType<typeof execute>>;
  stats: Record<Name, ReturnType<typeof stats>>;
};
export type RegimeState = {
  version: 'regime-live-v1'; startedAt: string; initialBTC: number; initialUSDT: number; initialBTCPrice: number;
  lastSlot: number; lastDecisionDay: number; closedDays: ClosedDay[];
  targets: Record<TimingName, boolean>; portfolios: Record<Name, Portfolio>; history: RegimeStep[];
};
type DailySource = (now: number) => Promise<ClosedDay[]>;

// Preserve the initial EMA seed across the rolling Kraken OHLC window.
// Append only new completed days; reject gaps and revised overlap rather than silently reseeding.
export function mergeClosedDays(previous: readonly ClosedDay[], incoming: readonly ClosedDay[], day: number): ClosedDay[] {
  if (incoming.length < 200 || incoming.at(-1)?.at !== day) throw new Error('Missing current closed daily history');
  featuresFromClosedDays(incoming); // validates dates, prices and continuity
  if (!previous.length) return incoming.map(x => ({ ...x }));
  const last = previous.at(-1)!;
  if (last.at > day) throw new Error('Daily history is ahead of snapshot');
  const old = new Map(previous.map(x => [x.at, x.close]));
  const overlap = incoming.find(x => x.at === last.at);
  if (!overlap) throw new Error('Daily history gap or missing overlap');
  for (const x of incoming) if (old.has(x.at) && old.get(x.at) !== x.close) throw new Error('Kraken revised a stored daily close');
  const result = [...previous, ...incoming.filter(x => x.at > last.at)].map(x => ({ ...x }));
  featuresFromClosedDays(result);
  return result;
}

export function validateRegime(q: RegimeState, parentLastSlot: number | null) {
  if (!q || q.version !== 'regime-live-v1' || q.initialBTC !== INITIAL_BTC || !Number.isFinite(Date.parse(q.startedAt)) ||
      !Number.isFinite(q.initialBTCPrice) || q.initialBTCPrice <= 0 || !Number.isFinite(q.initialUSDT) || Math.abs(q.initialUSDT - INITIAL_BTC * q.initialBTCPrice) > 1e-8 ||
      !Number.isSafeInteger(q.lastSlot) || parentLastSlot === null || q.lastSlot > parentLastSlot ||
      !Number.isSafeInteger(q.lastDecisionDay) || q.lastDecisionDay % DAY !== 0 || !Array.isArray(q.closedDays) || q.closedDays.length < 200 || q.closedDays.at(-1)?.at !== q.lastDecisionDay ||
      !Array.isArray(q.history) || !q.history.length || q.history[0].at !== q.startedAt || q.history.at(-1)?.slot !== q.lastSlot ||
      q.history.some((h, i) => !Number.isSafeInteger(h.slot) || !Number.isFinite(Date.parse(h.at)) || (i > 0 && (h.slot <= q.history[i-1].slot || Date.parse(h.at) < Date.parse(q.history[i-1].at))))) throw new Error('Invalid regime state; preserve tournament data');
  featuresFromClosedDays(q.closedDays);
  let lastDay = -Infinity;
  for (const h of q.history) if (h.decisionDay !== null) {
    if (h.decisionDay !== boundary(Date.parse(h.at)) || h.decisionDay <= lastDay || !h.signal) throw new Error('Invalid regime decision history');
    lastDay = h.decisionDay;
  }
  if (lastDay !== q.lastDecisionDay || timingNames.some(n => typeof q.targets?.[n] !== 'boolean')) throw new Error('Invalid regime targets');
  for (const n of regimeNames) {
    const p = q.portfolios?.[n];
    if (!p || !p.positions || !Array.isArray(p.memory) || ![p.cash, p.peak, p.peakBTC, p.maxDrawdownBtcPct, p.maxDrawdownPct, p.fees, p.slippageCost, p.buys, p.sells, ...symbols.map(s => p.positions[s])].every(x => Number.isFinite(x) && x >= 0) || p.positions.ETHUSDT !== 0 || p.positions.SOLUSDT !== 0) throw new Error(`Invalid regime portfolio: ${n}`);
  }
}

export async function advanceRegime(previous: RegimeState | undefined, m: Markets, r: Rules, at: string, slot: number, source: DailySource = getKrakenDailyCloses): Promise<RegimeState> {
  const now = Date.parse(at), day = boundary(now);
  if (!Number.isFinite(now) || !Number.isSafeInteger(slot)) throw new Error('Invalid regime slot');
  if (previous) {
    validateRegime(previous, previous.lastSlot);
    if (slot <= previous.lastSlot || now < Date.parse(previous.history.at(-1)!.at)) throw new Error('Duplicate or earlier regime step');
  }
  const decisionDue = !previous || day > previous.lastDecisionDay;
  // Fetch only on the first successful snapshot per UTC day. Fail closed on stale/missing data.
  const days = decisionDue ? mergeClosedDays(previous?.closedDays ?? [], await source(now), day) : previous!.closedDays;
  const signal = decisionDue ? featuresFromClosedDays(days).get(day)! : null;
  const initialBTCPrice = m.BTCUSDT.price;
  const q: RegimeState = previous ? structuredClone(previous) : {
    version: 'regime-live-v1', startedAt: at, initialBTC: INITIAL_BTC, initialBTCPrice, initialUSDT: INITIAL_BTC * initialBTCPrice,
    lastSlot: slot, lastDecisionDay: day, closedDays: days, targets: { crossEMA50_200: true, priceEMA50Band: true, volatilityEMA50: true },
    portfolios: record(() => newPortfolio(initialBTCPrice)), history: [],
  };
  for (const n of regimeNames) mark(q.portfolios[n], m);
  const decisions = record(() => hold('Not a daily decision slot'));
  decisions.holdBTC = hold('Passive BTC');
  decisions.holdUSDT = previous ? hold('Passive USDT') : order('SELL', 'Initial BTC to USDT conversion');
  const missedDays = previous && decisionDue ? Math.max(0, (day - previous.lastDecisionDay) / DAY - 1) : 0;
  if (decisionDue) {
    q.closedDays = days; q.lastDecisionDay = day;
    for (const n of timingNames) {
      const target = targetFor(n, signal!, q.targets[n]);
      if (target === undefined) throw new Error(`Incomplete daily indicators: ${n}`);
      q.targets[n] = target;
      const p = q.portfolios[n];
      decisions[n] = target && p.cash >= Number(r.BTCUSDT.minOrderAmt) ? order('BUY', 'Daily regime: BTC') :
        !target && p.positions.BTCUSDT > 0 ? order('SELL', 'Daily regime: cash') : hold('Already allocated to daily target');
    }
  }
  const outcomes = record(n => execute(q.portfolios[n], decisions[n], m, r, at, q.portfolios[n].cash));
  if (!previous && outcomes.holdUSDT.outcome !== 'simulated fill') throw new Error('Cannot initialize regime USDT benchmark');
  q.lastSlot = slot;
  q.history.push({ slot, at, decisionDay: decisionDue ? day : null, signal, decisionDelayMinutes: decisionDue ? (now - day) / 60_000 : null, missedDays, decisions, outcomes, stats: record(n => stats(q.portfolios[n], m, q.initialUSDT)) });
  return q;
}
