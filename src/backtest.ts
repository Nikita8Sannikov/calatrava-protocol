import { config } from './config.js';
import { decide, checkProvider, modelFor, parseProvider, type Provider, type Decision } from './ai.js';
import { getHistoricalCandles, getRules } from './bybit.js';
import { mkdirSync, writeFileSync, appendFileSync, readFileSync, existsSync, renameSync, rmSync, truncateSync, openSync, closeSync, fsyncSync } from 'node:fs';
import { randomUUID } from 'node:crypto';
import { resolve, dirname } from 'node:path';

const step = 900_000, fee = 0.001, slippage = 0.0005;
type Rules = Awaited<ReturnType<typeof getRules>>;
type Manifest = { version: 1; provider: Provider; model: string; symbol: string; start: number; end: number; count: number; initialCash: number; maxBuy: number; fee: number; slippage: number; candles: number[][]; rules: Rules };
type Event = Decision & { at: string; filled: boolean; cash: number; btc: number; equity: number; buyAndHold: number };
function arg(name: string) { return process.argv.find(v => v.startsWith(`--${name}=`))?.slice(name.length + 3); }
function integerArg(name: string, fallback: number, max: number) {
  const raw = arg(name), n = raw === undefined ? fallback : Number(raw);
  if (!Number.isInteger(n) || n < 1 || n > max) throw new Error(`--${name} must be 1..${max}`);
  return n;
}
function floorTo(value: number, precision: string) {
  const step = Number(precision);
  return Number((Math.floor(value / step) * step).toFixed((precision.split('.')[1] ?? '').length));
}
function atomicJson(path: string, value: unknown) {
  const tmp = `${path}.tmp`;
  writeFileSync(tmp, JSON.stringify(value, null, 2));
  renameSync(tmp, path);
}
function same(a: number, b: number) { return Number.isFinite(a) && Number.isFinite(b) && Math.abs(a - b) < 1e-8; }
function validate(m: Manifest, checkModel = true) {
  parseProvider(m.provider);
  if (m.version !== 1 || m.symbol !== config.symbol || (typeof m.model !== 'string' || !m.model || (checkModel && m.model !== modelFor(m.provider))) || m.initialCash !== config.initialCash || m.maxBuy !== config.maxBuy || m.fee !== fee || m.slippage !== slippage || !Number.isInteger(m.start) || !Number.isInteger(m.end) || m.start % step || m.end % step || m.start >= m.end || m.end > Math.floor(Date.now() / step) * step || m.end - m.start > 90 * 96 * step || !Number.isInteger(m.count) || m.count < 1 || m.count > (m.end - m.start) / step || !Array.isArray(m.candles) || m.candles.length !== (m.end - m.start) / step + 32 || m.candles.some((c, i) => c.length !== 6 || c.some(v => !Number.isFinite(v)) || c[0] !== m.start + (i - 32) * step || c.slice(1, 5).some(v => v <= 0) || c[5] < 0) || ![m.rules?.basePrecision, m.rules?.quotePrecision, m.rules?.minOrderAmt].every(v => Number.isFinite(Number(v)) && Number(v) > 0)) throw new Error('Invalid manifest or changed strategy configuration');
}
async function createManifest(provider: Provider, start: number, end: number, count: number): Promise<Manifest> {
  checkProvider(provider);
  const [candles, rules] = await Promise.all([getHistoricalCandles(start - 32 * step, end), getRules()]);
  const m: Manifest = { version: 1, provider, model: modelFor(provider), symbol: config.symbol, start, end, count, initialCash: config.initialCash, maxBuy: config.maxBuy, fee, slippage, candles, rules };
  validate(m); return m;
}
function loadEvents(path: string): Event[] {
  if (!existsSync(path)) return [];
  const bytes = readFileSync(path);
  const last = bytes.lastIndexOf(10);
  // Interrupted append: discard only an unterminated last record, never valid complete lines.
  if (last + 1 < bytes.length) { truncateSync(path, last + 1); console.log('Recovered incomplete last journal record'); }
  const text = bytes.subarray(0, last + 1).toString('utf8');
  return text ? text.trimEnd().split('\n').map(line => JSON.parse(line) as Event) : [];
}
function appendEvent(path: string, event: Event) {
  const fd = openSync(path, 'a');
  try { appendFileSync(fd, JSON.stringify(event) + '\n'); fsyncSync(fd); }
  finally { closeSync(fd); }
}
async function run(folder: string, resume: boolean) {
  const manifestPath = `${folder}/manifest.json`, summaryPath = `${folder}/summary.json`, eventsPath = `${folder}/events.jsonl`;
  let m: Manifest;
  let previousSummary: { iterations?: number } | undefined;
  if (resume) {
    if (existsSync(summaryPath)) previousSummary = JSON.parse(readFileSync(summaryPath, 'utf8'));
    if (existsSync(manifestPath)) m = JSON.parse(readFileSync(manifestPath, 'utf8')) as Manifest;
    else {
      // Legacy v0.2 run: dates and iteration count were persisted in summary.json.
      const old = JSON.parse(readFileSync(summaryPath, 'utf8'));
      if (old.model !== config.model || old.fee !== fee || old.slippage !== slippage) throw new Error('Unsupported legacy run configuration');
      console.log('Migrating v0.2 run: historical candles and rules will be fetched again.');
      m = await createManifest('groq', Date.parse(old.start), Date.parse(old.requestedEnd), old.plannedIterations);
    }
    validate(m);
    if (arg('provider') !== undefined && arg('provider') !== m.provider) throw new Error('Cannot change provider when resuming a run');
  } else if (arg('compare-from') !== undefined) {
    const provider = parseProvider(arg('provider') ?? 'groq');
    const source = resolve(arg('compare-from')!);
    if (dirname(source) !== resolve('backtests')) throw new Error('Reference must be a run directly inside backtests/');
    const reference = JSON.parse(readFileSync(`${source}/manifest.json`, 'utf8')) as Manifest;
    validate(reference, false);
    checkProvider(provider);
    m = { ...reference, provider, model: modelFor(provider) };
    validate(m);
  } else {
    const provider = parseProvider(arg('provider') ?? 'groq');
    const days = integerArg('days', 1, 90), count = integerArg('steps', days * 96, days * 96);
    const end = arg('end') ? Date.parse(arg('end')!) : Math.floor(Date.now() / step) * step;
    if (!Number.isFinite(end) || end % step || end > Math.floor(Date.now() / step) * step) throw new Error('Invalid --end (use UTC on a 15-minute boundary)');
    m = await createManifest(provider, end - days * 96 * step, end, count);
  }
  const { candles, rules, start, end, count, provider } = m;
  let cash = m.initialCash, btc = 0, buys = 0, sells = 0, peak = cash, maxDrawdown = 0, done = 0;
  const initialPrice = candles[32][1];
  const benchmarkBtc = m.initialCash / (initialPrice * (1 + slippage)) * (1 - fee);
  let lastPrice = initialPrice;
  function summary() {
    const equity = cash + btc * lastPrice, benchmark = benchmarkBtc * lastPrice;
    return { provider, model: m.model, start: new Date(start).toISOString(), requestedEnd: new Date(end).toISOString(), evaluatedUntil: new Date(start + done * step).toISOString(), iterations: done, plannedIterations: count, complete: done === count, cash, btc, equity, pnlPct: (equity / m.initialCash - 1) * 100, buyAndHold: benchmark, buyAndHoldPct: (benchmark / m.initialCash - 1) * 100, maxDrawdownPct: maxDrawdown * 100, buys, sells, fee, slippage, markPrice: lastPrice };
  }
  function apply(decision: Decision): Event {
    const c = candles[32 + done], open = c[1];
    let filled = false;
    if (decision.action === 'BUY') {
      const spend = floorTo(Math.min(m.maxBuy, cash * 0.99), rules.quotePrecision);
      if (spend > 0 && spend >= Number(rules.minOrderAmt)) { cash -= spend; btc += spend / (open * (1 + slippage)) * (1 - fee); buys++; filled = true; }
    } else if (decision.action === 'SELL') {
      const qty = floorTo(btc * 0.999, rules.basePrecision), value = qty * open * (1 - slippage);
      if (qty > 0 && value >= Number(rules.minOrderAmt)) { cash += value * (1 - fee); btc -= qty; sells++; filled = true; }
    }
    lastPrice = c[4];
    const equity = cash + btc * lastPrice;
    peak = Math.max(peak, equity); maxDrawdown = Math.max(maxDrawdown, (peak - equity) / peak); done++;
    return { at: new Date(c[0]).toISOString(), ...decision, filled, cash, btc, equity, buyAndHold: benchmarkBtc * lastPrice };
  }
  if (resume) {
    const events = loadEvents(eventsPath);
    if (events.length > count || (previousSummary?.iterations ?? 0) > events.length) throw new Error('Journal and summary disagree; refusing to resume');
    for (const e of events) {
      if (!['BUY', 'SELL', 'HOLD'].includes(e.action) || typeof e.reason !== 'string') throw new Error('Invalid journal decision');
      const restored = apply({ action: e.action, reason: e.reason });
      if (e.at !== restored.at || e.filled !== restored.filled || !(['cash', 'btc', 'equity', 'buyAndHold'] as const).every(k => same(e[k], restored[k]))) throw new Error(`Journal mismatch at ${e.at}; refusing to resume`);
    }
  }
  if (!existsSync(manifestPath)) atomicJson(manifestPath, m);
  atomicJson(summaryPath, summary());
  console.log(`${resume ? 'Resuming' : 'Backtest only'}. ${provider}/${m.model}. ${done}/${count} completed. Output: ${folder}`);
  if (done < count) checkProvider(provider);
  while (done < count) {
    const i = 32 + done, history = candles.slice(i - 32, i), price = history[history.length - 1][4];
    const decision = await decide({ price, bid: price * (1 - slippage), ask: price * (1 + slippage), candles: history }, { cash, btc }, provider);
    const event = apply(decision);
    appendEvent(eventsPath, event);
    atomicJson(summaryPath, summary());
    console.log(`[${done}/${count}] ${event.at} ${event.action}${event.filled ? ' FILLED' : ''} | ${event.equity.toFixed(4)} USDT | ${event.reason}`);
  }
  console.log('Backtest finished:', summary());
}
async function main() {
  const resume = arg('resume');
  if (resume !== undefined && (!resume || ['days', 'steps', 'end', 'compare-from'].some(k => arg(k) !== undefined))) throw new Error('Use --resume=backtests/<run> without --days, --steps or --end');
  if (arg('compare-from') !== undefined && (!arg('compare-from') || ['days', 'steps', 'end'].some(k => arg(k) !== undefined))) throw new Error('Use --compare-from=backtests/<run> with --provider, without --days, --steps or --end');
  const root = resolve('backtests');
  const folder = resume !== undefined ? resolve(resume) : `${root}/${new Date().toISOString().replace(/[:.]/g, '-')}-${randomUUID().slice(0, 8)}`;
  if (dirname(folder) !== root || (resume !== undefined && !existsSync(folder))) throw new Error('Resume must point to an existing run directly inside backtests/');
  if (resume === undefined) mkdirSync(folder, { recursive: true });
  const lock = `${folder}/.run-lock`;
  try { mkdirSync(lock); } catch { throw new Error('Run is locked. Check no other process is running before removing .run-lock'); }
  const cleanup = () => rmSync(lock, { recursive: true, force: true });
  const onInt = () => process.exit(130), onTerm = () => process.exit(143);
  process.once('exit', cleanup); process.once('SIGINT', onInt); process.once('SIGTERM', onTerm);
  try { await run(folder, resume !== undefined); }
  finally { cleanup(); process.removeListener('exit', cleanup); process.removeListener('SIGINT', onInt); process.removeListener('SIGTERM', onTerm); }
}
main().catch(e => { console.error('Backtest stopped:', e instanceof Error ? e.message : e); process.exitCode = 1; });
