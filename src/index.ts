import { randomUUID } from 'node:crypto';
import { appendFileSync, existsSync, mkdirSync, readFileSync, renameSync, rmdirSync, writeFileSync } from 'node:fs';
import { setTimeout as sleep } from 'node:timers/promises';
import { config } from './config.js';
import { decide } from './ai.js';
import { getBalance, getMarket, getRules, placeOrder, getOrder, BybitError } from './bybit.js';

type Pending = { link: string; side: 'BUY' | 'SELL'; qty: string };
type State = { cash: number; btc: number; startPrice: number; startedAt: number; pending?: Pending };
const file = 'data/portfolio.json';
const lock = 'data/lock';
const terminal = new Set(['Filled', 'Cancelled', 'Rejected', 'PartiallyFilledCanceled', 'Deactivated']);
const stop = new AbortController();
for (const signal of ['SIGINT', 'SIGTERM'] as const) process.on(signal, () => stop.abort());

function save(s: State) {
  writeFileSync(`${file}.tmp`, JSON.stringify(s, null, 2));
  renameSync(`${file}.tmp`, file);
}
function log(event: Record<string, unknown>) {
  const entry = { at: new Date().toISOString(), ...event };
  console.log(entry);
  appendFileSync('data/events.jsonl', JSON.stringify(entry) + '\n');
}
function floorTo(value: number, precision: string): string {
  const step = Number(precision);
  const digits = (precision.split('.')[1] ?? '').length;
  return (Math.floor(value / step) * step).toFixed(digits);
}

// Never re-submit an order with an uncertain outcome. Reconcile it by its unique ID.
async function reconcile(s: State): Promise<State> {
  const p = s.pending;
  if (!p) return s;
  for (let i = 0; i < 12; i++) {
    const o = await getOrder(p.link);
    if (o && terminal.has(o.orderStatus)) {
      if (o.orderLinkId !== p.link || o.side !== (p.side === 'BUY' ? 'Buy' : 'Sell')) throw new Error('Unexpected order identity');
      const qty = Number(o.cumExecQty), value = Number(o.cumExecValue);
      if (!Number.isFinite(qty) || !Number.isFinite(value) || qty < 0 || value < 0 || (qty === 0) !== (value === 0)) throw new Error('Invalid execution');
      if (qty > 0 && (!o.cumFeeDetail || !Object.keys(o.cumFeeDetail).length)) throw new Error('Missing fee details; check order manually');
      const fees = o.cumFeeDetail ?? {};
      if (Object.keys(fees).some(k => k !== 'BTC' && k !== 'USDT')) throw new Error('Unsupported fee currency; check order manually');
      const btcFee = Number(fees.BTC ?? 0), cashFee = Number(fees.USDT ?? 0);
      const cash = s.cash + (p.side === 'BUY' ? -value : value) - cashFee;
      const btc = s.btc + (p.side === 'BUY' ? qty : -qty) - btcFee;
      if (![cash, btc, btcFee, cashFee].every(Number.isFinite) || cash < -1e-8 || btc < -1e-12) throw new Error('Portfolio limit exceeded; check order manually');
      const next: State = { cash: Math.max(0, cash), btc: Math.max(0, btc), startPrice: s.startPrice, startedAt: s.startedAt };
      save(next);
      log({ type: 'fill', side: p.side, order: p.link, status: o.orderStatus, qty, value, fees, ...next });
      return next;
    }
    await sleep(1500);
  }
  throw new Error(`Unconfirmed order ${p.link}. No more trades. Restart to reconcile; never delete portfolio.json to bypass this.`);
}

async function main() {
  const balance = await getBalance();
  console.log('Bybit DEMO connected:', balance.list[0]?.coin.map(c => ({ coin: c.coin, balance: c.walletBalance })));
  const rules = await getRules();
  const firstMarket = await getMarket();
  if (process.argv.includes('--check')) {
    console.log('Market BTCUSDT:', firstMarket.price);
    console.log('Groq:', await decide(firstMarket, { cash: 50, btc: 0 }));
    console.log('Connection check only. No orders submitted.');
    return;
  }
  mkdirSync('data', { recursive: true });
  try { mkdirSync(lock); } catch { throw new Error('Agent already running or stale data/lock. Verify no other process is running before removing the empty lock directory.'); }
  try {
    if (existsSync('data/multi-portfolio.json')) throw new Error('Portfolio migrated to multi-demo. Use src/multi-demo.ts; do not delete the multi state.');
    let s: State;
    if (existsSync(file)) {
      s = JSON.parse(readFileSync(file, 'utf8')) as State;
      if (![s.cash, s.btc, s.startPrice, s.startedAt].every(Number.isFinite) || s.cash < 0 || s.btc < 0 || s.startPrice <= 0 || s.startedAt <= 0) throw new Error('Invalid saved portfolio');
    } else {
      s = { cash: config.initialCash, btc: 0, startPrice: firstMarket.price, startedAt: Date.now() };
      save(s);
    }
    s = await reconcile(s);
    while (!stop.signal.aborted && Date.now() - s.startedAt < config.durationMs) {
      try {
        const market = await getMarket();
        const equity = s.cash + s.btc * market.price;
        const benchmark = config.initialCash * market.price / s.startPrice;
        log({ type: 'portfolio', cash: s.cash, btc: s.btc, equity, pnlPct: (equity / config.initialCash - 1) * 100, buyAndHold: benchmark });
        const decision = await decide(market, { cash: s.cash, btc: s.btc });
        log({ type: 'decision', ...decision });
        const qty = decision.action === 'BUY'
          ? floorTo(Math.min(config.maxBuy, s.cash * 0.99), rules.quotePrecision)
          : floorTo(s.btc * 0.999, rules.basePrecision);
        const notional = decision.action === 'BUY' ? Number(qty) : Number(qty) * market.bid;
        if (!stop.signal.aborted && Date.now() - s.startedAt < config.durationMs && decision.action !== 'HOLD' && Number(qty) > 0 && notional >= Number(rules.minOrderAmt)) {
          // Persist intent before any network call. A failed request may still have executed.
          const pending: Pending = { link: randomUUID(), side: decision.action, qty };
          s = { ...s, pending };
          save(s);
          try {
            await placeOrder(pending.side, pending.qty, pending.link);
          } catch (error) {
            // Only a documented, explicit insufficient-balance response is safe to clear.
            // Timeout, duplicate ID and other ambiguous errors retain the pending order.
            if (!(error instanceof BybitError) || error.code !== 170131) throw error;
            const { pending: rejected, ...next } = s;
            save(next);
            s = next;
            log({ type: 'rejected', order: rejected?.link, code: error.code, message: error.message });
          }
          if (s.pending) s = await reconcile(s);
        }
      } catch (error) {
        log({ type: 'error', message: error instanceof Error ? error.message : String(error) });
        if (s.pending) throw error; // fail closed if a trade may have been submitted
      }
      if (!stop.signal.aborted) await sleep(config.intervalMs, undefined, { signal: stop.signal }).catch(e => { if (!stop.signal.aborted) throw e; });
    }
    console.log('Agent stopped. Portfolio saved:', s);
  } finally {
    rmdirSync(lock);
  }
}

main().catch(e => { console.error(e instanceof Error ? e.message : e); process.exitCode = 1; });
