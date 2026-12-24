import { randomUUID } from 'node:crypto';
import { appendFileSync, existsSync, mkdirSync, readFileSync, renameSync, rmdirSync, writeFileSync } from 'node:fs';
import { setTimeout as sleep } from 'node:timers/promises';
import { config } from './config.js';
import { decideMulti, checkProvider, parseProvider, modelFor } from './ai.js';
import type { NewsContext } from './ai.js';
import { getNews } from './news.js';
import { readDemoMemory, tradeMemory } from './trade-memory.js';
import { riskView, buyCap } from './risk.js';
import { getBalance, getMarket, getRules, placeOrder, getOrder, BybitError } from './bybit.js';

const symbols = ['BTCUSDT', 'ETHUSDT', 'SOLUSDT'] as const;
type Symbol = typeof symbols[number];
type Pending = { symbol: Symbol; side: 'BUY' | 'SELL'; qty: string; link: string };
type State = { version: 1; cash: number; positions: Record<Symbol, number>; startedAt: number; startPrice: number; pending?: Pending };
const file = 'data/multi-portfolio.json', oldFile = 'data/portfolio.json', lock = 'data/lock';
const terminal = new Set(['Filled', 'Cancelled', 'Rejected', 'PartiallyFilledCanceled', 'Deactivated']);
const stop = new AbortController();
for (const signal of ['SIGINT', 'SIGTERM'] as const) process.on(signal, () => stop.abort());
function record<T>(fn: (s: Symbol) => T): Record<Symbol, T> { return Object.fromEntries(symbols.map(s => [s, fn(s)])) as Record<Symbol, T>; }
function base(s: Symbol) { return s.slice(0, -4); }
function read(path: string) { return JSON.parse(readFileSync(path, 'utf8')); }
function save(s: State) { writeFileSync(`${file}.tmp`, JSON.stringify(s, null, 2)); renameSync(`${file}.tmp`, file); }
function log(event: Record<string, unknown>) { const e = { at: new Date().toISOString(), ...event }; console.log(e); appendFileSync('data/multi-events.jsonl', JSON.stringify(e) + '\n'); }
function valid(n: number) { return Number.isFinite(n) && n >= 0; }
function validate(s: State) {
  if (s.version !== 1 || !valid(s.cash) || !s.positions || !symbols.every(k => valid(s.positions[k])) || !valid(s.startedAt) || s.startedAt === 0 || !valid(s.startPrice) || s.startPrice === 0) throw new Error('Invalid multi portfolio');
  if (s.pending && (!symbols.includes(s.pending.symbol) || !['BUY','SELL'].includes(s.pending.side) || !s.pending.link || !valid(Number(s.pending.qty)) || Number(s.pending.qty) === 0)) throw new Error('Invalid pending order');
}
function floorTo(value: number, precision: string) { const p = Number(precision); return (Math.floor(value / p) * p).toFixed((precision.split('.')[1] ?? '').length); }
async function verifyBalance(s: State) {
  const wallet = await getBalance('USDT,BTC,ETH,SOL');
  const coins = wallet.list[0]?.coin;
  if (!coins) throw new Error('Missing demo wallet');
  const required = { USDT: s.cash, BTC: s.positions.BTCUSDT, ETH: s.positions.ETHUSDT, SOL: s.positions.SOLUSDT };
  for (const [coin, qty] of Object.entries(required)) {
    const b = coins.find(c => c.coin === coin);
    const available = b ? Number(b.walletBalance) - Number(b.locked || 0) : 0;
    if (!Number.isFinite(available) || (b && Number(b.spotBorrow || 0) !== 0) || available + 1e-8 < qty) throw new Error(`Demo wallet mismatch for ${coin}: tracked=${qty}, available=${available}. No orders sent.`);
  }
}
async function reconcile(s: State): Promise<State> {
  const p = s.pending; if (!p) return s;
  for (let i=0;i<12;i++) {
    const o = await getOrder(p.link, p.symbol);
    if (o && terminal.has(o.orderStatus)) {
      if (o.orderLinkId !== p.link || (o.symbol && o.symbol !== p.symbol) || o.side !== (p.side === 'BUY' ? 'Buy' : 'Sell')) throw new Error('Unexpected order identity');
      const qty = Number(o.cumExecQty), value = Number(o.cumExecValue);
      if (!valid(qty) || !valid(value) || (qty === 0) !== (value === 0)) throw new Error('Invalid execution');
      if (qty > 0 && (!o.cumFeeDetail || !Object.keys(o.cumFeeDetail).length)) throw new Error('Missing fee details; reconcile manually');
      const fees = o.cumFeeDetail ?? {}, coin = base(p.symbol);
      if (Object.keys(fees).some(k => k !== coin && k !== 'USDT')) throw new Error('Unsupported fee currency; reconcile manually');
      const baseFee=Number(fees[coin]??0), cashFee=Number(fees.USDT??0);
      const cash=s.cash+(p.side==='BUY'?-value:value)-cashFee, quantity=s.positions[p.symbol]+(p.side==='BUY'?qty:-qty)-baseFee;
      if (![cash,quantity,baseFee,cashFee].every(Number.isFinite) || cash < -1e-8 || quantity < -1e-12) throw new Error('Portfolio limit exceeded');
      const {pending: _, ...rest}=s;
      const next: State={...rest,cash:Math.max(0,cash),positions:{...s.positions,[p.symbol]:Math.max(0,quantity)}};
      save(next); log({type:'fill',symbol:p.symbol,side:p.side,order:p.link,status:o.orderStatus,qty,value,fees,cash:next.cash,positions:next.positions}); return next;
    }
    await sleep(1500);
  }
  throw new Error(`Unconfirmed ${p.symbol} order ${p.link}. Restart to reconcile; never delete portfolio state.`);
}
async function load(): Promise<State> {
  if (existsSync(file)) { const s=read(file) as State; validate(s); return s; }
  if (!existsSync(oldFile)) throw new Error('No original portfolio. Start the BTC demo first; no automatic reset to 50 USDT.');
  const old=read(oldFile);
  if (old.pending) throw new Error('Original BTC portfolio has pending order. Reconcile using npm start before migrating.');
  const s:State={version:1,cash:old.cash,positions:{BTCUSDT:old.btc,ETHUSDT:0,SOLUSDT:0},startedAt:old.startedAt,startPrice:old.startPrice};
  validate(s); return s;
}
async function newsContext(): Promise<NewsContext> {
  try {
    const snapshot = await getNews();
    const now = Date.now();
    const fetched = Date.parse(snapshot.fetchedAt);
    if (!Number.isFinite(fetched) || fetched > now || now - fetched >= 60 * 60 * 1000) {
      throw new Error('Invalid or stale news snapshot');
    }
    const items: NewsContext['items'] = [];
    const seen = new Set<string>();
    if (snapshot.status === 'ok' && Array.isArray(snapshot.items)) {
      for (const item of snapshot.items) {
        if (!item || typeof item.title !== 'string' || typeof item.content !== 'string' || typeof item.url !== 'string' || typeof item.published_date !== 'string' || !Number.isFinite(item.score)) continue;
        const published = Date.parse(item.published_date);
        if (!Number.isFinite(published) || published > fetched || fetched - published > 24 * 60 * 60 * 1000) continue;
        if (seen.has(item.url)) continue;
        seen.add(item.url);
        items.push({ title: item.title.slice(0, 200), url: item.url.slice(0, 400), content: item.content.slice(0, 750), published_date: item.published_date, score: item.score });
        if (items.length >= 3) break;
      }
    }
    return { fetchedAt: snapshot.fetchedAt, status: snapshot.status, items };
  } catch (error) {
    console.warn('[NEWS] Context unavailable:', error);
    return { fetchedAt: new Date().toISOString(), status: 'error', items: [] };
  }
}
async function main() {
  const provider=parseProvider(process.argv.find(v=>v.startsWith('--provider='))?.slice(11) ?? 'ollama');
  const checking=process.argv.includes('--check'), once=process.argv.includes('--once');
  const memory=process.argv.includes('--memory');
  const risk=process.argv.includes('--risk');
  const newsEnabled=process.argv.includes('--news'), compareNews=process.argv.includes('--compare-news');
  if (compareNews && (!checking || !newsEnabled)) throw new Error('--compare-news requires --check --news');
  const analytics=process.argv.includes('--analytics')?'indicators-v1':'raw';
  if (!checking && !once && !process.argv.includes('--trade')) throw new Error('Use --check, --once (one demo iteration), or --trade (continuous demo).');
  checkProvider(provider);
  mkdirSync('data',{recursive:true});
  try { mkdirSync(lock); } catch { throw new Error('Agent already running or stale data/lock. Verify no other process before removing lock.'); }
  try {
    let s=await load();
    if (checking && s.pending) throw new Error('Pending order: run with --once to reconcile before trading.');
    if (!checking && s.pending) s=await reconcile(s);
    await verifyBalance(s);
    const rules=Object.fromEntries(await Promise.all(symbols.map(async k=>[k,await getRules(k)] as const))) as Record<Symbol,Awaited<ReturnType<typeof getRules>>>;
    console.log(`Bybit DEMO multi: ${provider}/${modelFor(provider)} [${analytics}${memory?'+memory-v1':''}${risk?'+risk-v1':''}${newsEnabled?'+news-v1':''}]`);
    if (!checking && !existsSync(file)) { save(s); log({type:'migration',cash:s.cash,positions:s.positions,startedAt:s.startedAt}); }
    do {
      if (!checking && (stop.signal.aborted || Date.now()-s.startedAt>=config.durationMs)) break;
      await verifyBalance(s);
      const markets=Object.fromEntries(await Promise.all(symbols.map(async k=>[k,await getMarket(k)] as const))) as Record<Symbol,Awaited<ReturnType<typeof getMarket>>>;
      const equity=s.cash+symbols.reduce((sum,k)=>sum+s.positions[k]*markets[k].price,0);
      const portfolio={cash:s.cash,positions:record(k=>({quantity:s.positions[k],valueUSDT:s.positions[k]*markets[k].price}))};
      const riskSnapshot=risk?riskView(portfolio,config.maxBuy):undefined;
      const report={type:'portfolio',...portfolio,...(riskSnapshot?{risk:riskSnapshot}:{}),equity,pnlPct:(equity/config.initialCash-1)*100,btcBuyAndHold:config.initialCash*markets.BTCUSDT.price/s.startPrice};
      if(checking)console.log(report);else log(report);
      const memorySnapshot=memory?tradeMemory(readDemoMemory('data/multi-events.jsonl'),markets):undefined;
      const news=newsEnabled?await newsContext():undefined;
      if(news) console.log('[NEWS] Context:', {status:news.status,fetchedAt:news.fetchedAt,items:news.items.map(item=>item.title)});
      // Keep the original prompt when no usable news is available.
      const usableNews=news?.status==='ok' && news.items.length>0?news:undefined;
      if(compareNews){
        const baseline=await decideMulti(markets,portfolio,provider,'demo',analytics,memorySnapshot,riskSnapshot);
        const withNews=usableNews?await decideMulti(markets,portfolio,provider,'demo',analytics,memorySnapshot,riskSnapshot,usableNews):null;
        console.log({type:'news_comparison',baseline,withNews,news});
        console.log('Check only. No orders submitted, no migration saved.');return;
      }
      const d=await decideMulti(markets,portfolio,provider,'demo',analytics,memorySnapshot,riskSnapshot,usableNews);
      if(checking){console.log(d);console.log('Check only. No orders submitted, no migration saved.');return;}
      log({type:'decision',analytics,risk:risk?'risk-v1':'off',...(news?{news}:{}),...d});
      if(d.action!=='HOLD' && d.symbol && !stop.signal.aborted && Date.now()-s.startedAt<config.durationMs){
        const k=d.symbol as Symbol;
        if(!symbols.includes(k))throw new Error('Invalid symbol');
        const r=rules[k], original=Math.min(config.maxBuy,s.cash*0.99), cap=riskSnapshot?buyCap(riskSnapshot,k):original;
        const qty=d.action==='BUY'?floorTo(cap,r.quotePrecision):floorTo(s.positions[k]*0.999,r.basePrecision);
        if(d.action==='BUY' && risk && cap<original-1e-8)log({type:'risk_limit',symbol:k,original,allowed:cap});
        const notional=d.action==='BUY'?Number(qty):Number(qty)*markets[k].bid;
        if(Number(qty)>0 && notional>=Number(r.minOrderAmt)){
          await verifyBalance(s);
          if(stop.signal.aborted)break;
          const pending:Pending={symbol:k,side:d.action,qty,link:randomUUID()};
          s={...s,pending};save(s);
          try { await placeOrder(pending.side,pending.qty,pending.link,k); }
          catch(e){ if(!(e instanceof BybitError)||e.code!==170131)throw e; const {pending:_,...next}=s;save(next);s=next;log({type:'rejected',symbol:k,code:e.code,message:e.message}); }
          if(s.pending)s=await reconcile(s);
        }else log({type:'skipped',symbol:k,reason:'Insufficient tracked balance / minimum order'});
      }
      if(once||stop.signal.aborted)break;
      await sleep(config.intervalMs,undefined,{signal:stop.signal}).catch(e=>{if(!stop.signal.aborted)throw e;});
    }while(!stop.signal.aborted);
    console.log('Multi agent stopped. Portfolio saved:',s);
  }finally{rmdirSync(lock);}
}
main().catch(e=>{console.error(e instanceof Error?e.message:e);process.exitCode=1;});
