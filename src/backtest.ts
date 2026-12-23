import { config } from './config.js';
import { decide } from './ai.js';
import { getHistoricalCandles, getRules } from './bybit.js';
import { mkdirSync, writeFileSync, appendFileSync } from 'node:fs';
import { randomUUID } from 'node:crypto';

const step = 900_000;
const fee = 0.001;
const slippage = 0.0005; // assumed 0.05% per fill; actual historical quotes unavailable
function integerArg(name: string, fallback: number, max: number) {
  const raw = process.argv.find(v => v.startsWith(`--${name}=`));
  const n = raw ? Number(raw.split('=')[1]) : fallback;
  if (!Number.isInteger(n) || n < 1 || n > max) throw new Error(`--${name} must be 1..${max}`);
  return n;
}
function floorTo(value: number, precision: string) {
  const step = Number(precision);
  return Number((Math.floor(value / step) * step).toFixed((precision.split('.')[1] ?? '').length));
}
async function main() {
  const days = integerArg('days', 1, 90);
  const count = integerArg('steps', days * 96, days * 96);
  const endArg = process.argv.find(v => v.startsWith('--end='));
  const end = endArg ? Date.parse(endArg.slice(6)) : Math.floor(Date.now() / step) * step;
  if (!Number.isFinite(end) || end % step || end > Math.floor(Date.now() / step) * step) throw new Error('Invalid --end (use UTC on a 15-minute boundary)');
  const start = end - days * 96 * step;
  const [candles, rules] = await Promise.all([getHistoricalCandles(start - 32 * step, end), getRules()]);
  const folder = `backtests/${new Date().toISOString().replace(/[:.]/g, '-')}-${randomUUID().slice(0, 8)}`;
  mkdirSync(folder, { recursive: true });
  let cash: number = config.initialCash, btc = 0, buys = 0, sells = 0, peak: number = cash, maxDrawdown = 0;
  const initialPrice = candles[32][1];
  const benchmarkBtc = config.initialCash / (initialPrice * (1 + slippage)) * (1 - fee);
  let done = 0, lastPrice = initialPrice;
  function summary() {
    const equity = cash + btc * lastPrice;
    const benchmark = benchmarkBtc * lastPrice;
    return { model: config.model, start: new Date(start).toISOString(), requestedEnd: new Date(end).toISOString(), evaluatedUntil: new Date(start + done * step).toISOString(), iterations: done, plannedIterations: count, complete: done === count, cash, btc, equity, pnlPct: (equity / config.initialCash - 1) * 100, buyAndHold: benchmark, buyAndHoldPct: (benchmark / config.initialCash - 1) * 100, maxDrawdownPct: maxDrawdown * 100, buys, sells, fee, slippage, markPrice: lastPrice };
  }
  function persist() { writeFileSync(`${folder}/summary.json`, JSON.stringify(summary(), null, 2)); }
  console.log(`Backtest only. ${count} AI requests. Output: ${folder}`);
  persist();
  for (let i = 32; i < 32 + count; i++) {
    const history = candles.slice(i - 32, i);
    const price = history[history.length - 1][4];
    // No data from the execution candle enters the AI prompt.
    const decision = await decide({ price, bid: price * (1 - slippage), ask: price * (1 + slippage), candles: history }, { cash, btc });
    const open = candles[i][1];
    let filled = false;
    if (decision.action === 'BUY') {
      const spend = floorTo(Math.min(config.maxBuy, cash * 0.99), rules.quotePrecision);
      if (spend > 0 && spend >= Number(rules.minOrderAmt)) {
        cash -= spend;
        btc += spend / (open * (1 + slippage)) * (1 - fee);
        buys++; filled = true;
      }
    } else if (decision.action === 'SELL') {
      const qty = floorTo(btc * 0.999, rules.basePrecision);
      const value = qty * open * (1 - slippage);
      if (qty > 0 && value >= Number(rules.minOrderAmt)) {
        cash += value * (1 - fee);
        btc -= qty;
        sells++; filled = true;
      }
    }
    lastPrice = candles[i][4];
    const equity = cash + btc * lastPrice;
    peak = Math.max(peak, equity);
    maxDrawdown = Math.max(maxDrawdown, (peak - equity) / peak);
    done++;
    const event = { at: new Date(candles[i][0]).toISOString(), ...decision, filled, cash, btc, equity, buyAndHold: benchmarkBtc * lastPrice };
    appendFileSync(`${folder}/events.jsonl`, JSON.stringify(event) + '\n');
    persist();
    console.log(`[${done}/${count}] ${event.at} ${decision.action}${filled ? ' FILLED' : ''} | ${equity.toFixed(4)} USDT | ${decision.reason}`);
  }
  console.log('Backtest finished:', summary());
}
main().catch(e => { console.error('Backtest stopped:', e instanceof Error ? e.message : e); process.exitCode = 1; });
