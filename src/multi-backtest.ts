import { config } from './config.js';
import { decideMulti, checkProvider, modelFor, parseProvider, type Provider, type MultiDecision, type Analytics } from './ai.js';
import { getHistoricalCandles, getRules, type Market } from './bybit.js';
import { mkdirSync, readFileSync, writeFileSync, renameSync, rmSync } from 'node:fs';
import { randomUUID } from 'node:crypto';
import { dirname, resolve } from 'node:path';
import { tradeMemory, type MemoryEntry } from './trade-memory.js';
import { riskView, buyCap } from './risk.js';

const step = 900_000, fee = 0.001, slippage = 0.0005;
const symbols = ['BTCUSDT', 'ETHUSDT', 'SOLUSDT'] as const;
type Symbol = typeof symbols[number];
type Rules = Awaited<ReturnType<typeof getRules>>;
type Manifest = { version: 1; analytics?: Analytics; memory?: boolean; risk?: 'risk-v1'; provider: Provider; model: string; start: number; end: number; count: number; initialCash: number; maxBuy: number; fee: number; slippage: number; markets: Record<Symbol, { candles: number[][]; rules: Rules }> };
type Event = MultiDecision & { at: string; filled: boolean; note: string; cash: number; equity: number; positions: Record<string, number>; buyAndHold: number };
function arg(name: string) { return process.argv.find(v => v.startsWith(`--${name}=`))?.slice(name.length + 3); }
function integer(name: string, fallback: number, max: number) { const n = Number(arg(name) ?? fallback); if (!Number.isInteger(n) || n < 1 || n > max) throw new Error(`Invalid --${name}: 1..${max}`); return n; }
function atomic(path: string, value: unknown) { writeFileSync(`${path}.tmp`, JSON.stringify(value, null, 2)); renameSync(`${path}.tmp`, path); }
function floorTo(value: number, precision: string) { const p = Number(precision); return Number((Math.floor(value / p) * p).toFixed((precision.split('.')[1] ?? '').length)); }
function record<T>(fn: (s: Symbol) => T): Record<Symbol, T> { return Object.fromEntries(symbols.map(s => [s, fn(s)])) as Record<Symbol, T>; }
function read<T>(path: string): T { return JSON.parse(readFileSync(path, 'utf8')) as T; }
function validate(m: Manifest) {
  parseProvider(m.provider);
  if (m.risk !== undefined && m.risk !== 'risk-v1') throw new Error('Unknown risk version');
  if (m.memory !== undefined && typeof m.memory !== 'boolean') throw new Error('Invalid memory flag');
  if (m.analytics !== undefined && m.analytics !== 'raw' && m.analytics !== 'indicators-v1') throw new Error('Unknown analytics version');
  if (m.version !== 1 || !m.model || m.initialCash !== config.initialCash || m.maxBuy !== config.maxBuy || m.fee !== fee || m.slippage !== slippage || !Number.isInteger(m.start) || !Number.isInteger(m.end) || m.start % step || m.end % step || m.end <= m.start || m.end > Math.floor(Date.now()/step)*step || m.end - m.start > 90*96*step || !Number.isInteger(m.count) || m.count < 1 || m.count > (m.end-m.start)/step) throw new Error('Invalid multi manifest');
  for (const s of symbols) {
    const data = m.markets[s];
    if (!data || data.candles.length !== (m.end-m.start)/step+32 || data.candles.some((c,i) => c.length !== 6 || c.some(v => !Number.isFinite(v)) || c[0] !== m.start+(i-32)*step || c.slice(1,5).some(v => v<=0) || c[5]<0) || ![data.rules.basePrecision,data.rules.quotePrecision,data.rules.minOrderAmt].every(v => Number.isFinite(Number(v)) && Number(v)>0)) throw new Error(`Invalid historical data: ${s}`);
  }
}
async function main() {
  const root = resolve('backtests'), resume = arg('resume'), compare = arg('compare-from');
  const analytics = process.argv.includes('--analytics'), raw = process.argv.includes('--raw');
  const memory = process.argv.includes('--memory'), noMemory = process.argv.includes('--no-memory');
  const risk = process.argv.includes('--risk'), noRisk = process.argv.includes('--no-risk');
  if (risk && noRisk) throw new Error('Choose --risk or --no-risk');
  if (memory && noMemory) throw new Error('Choose --memory or --no-memory');
  if (analytics && raw) throw new Error('Choose --analytics or --raw');
  if (resume !== undefined && (analytics || raw || memory || noMemory || risk || noRisk || compare !== undefined || ['days','steps','end','provider'].some(k=>arg(k)!==undefined))) throw new Error('Use --resume alone');
  if (compare !== undefined && ['days','steps','end'].some(k=>arg(k)!==undefined)) throw new Error('Use --compare-from with --provider only');
  const reference = (v: string) => { const p = resolve(v); if (dirname(p)!==root) throw new Error('Use a folder directly inside backtests/'); return p; };
  const folder = resume !== undefined ? reference(resume) : `${root}/multi-${new Date().toISOString().replace(/[:.]/g,'-')}-${randomUUID().slice(0,8)}`;
  if (resume === undefined) mkdirSync(folder,{recursive:true});
  const lock = `${folder}/.run-lock`;
  try { mkdirSync(lock); } catch { throw new Error('Run locked or missing'); }
  const cleanup = () => rmSync(lock,{recursive:true,force:true});
  const onInt = () => process.exit(130), onTerm = () => process.exit(143);
  process.once('exit',cleanup); process.once('SIGINT',onInt); process.once('SIGTERM',onTerm);
  try {
    let m: Manifest;
    let events: Event[] = [];
    const path = `${folder}/multi-state.json`;
    if (resume !== undefined) { const saved = read<{manifest:Manifest;events:Event[]}>(path); m=saved.manifest; events=saved.events; }
    else {
      const provider = parseProvider(arg('provider') ?? 'ollama'); checkProvider(provider);
      if (compare !== undefined) { const source = read<{manifest:Manifest}>(`${reference(compare)}/multi-state.json`).manifest; validate(source); m={...source,provider,model:modelFor(provider), ...(analytics ? {analytics:'indicators-v1' as const} : raw ? {analytics:'raw' as const} : {}), ...(memory || noMemory ? {memory} : {}), ...(risk ? {risk:'risk-v1' as const} : noRisk ? {risk:undefined} : {})}; }
      else {
        const days=integer('days',1,90), count=integer('steps',days*96,days*96);
        const end=arg('end') ? Date.parse(arg('end')!) : Math.floor(Date.now()/step)*step;
        if (!Number.isFinite(end) || end%step || end>Math.floor(Date.now()/step)*step) throw new Error('Invalid --end');
        const start=end-days*96*step;
        const entries=await Promise.all(symbols.map(async s=>[s,{candles:await getHistoricalCandles(start-32*step,end,s),rules:await getRules(s)}] as const));
        m={version:1,memory,...(risk?{risk:'risk-v1' as const}:{}),analytics:analytics?'indicators-v1':'raw',provider,model:modelFor(provider),start,end,count,initialCash:config.initialCash,maxBuy:config.maxBuy,fee,slippage,markets:Object.fromEntries(entries) as Manifest['markets']};
      }
    }
    validate(m); if (m.model!==modelFor(m.provider)) throw new Error('Cannot change model on resume');
    if (!Array.isArray(events) || events.length>m.count) throw new Error('Invalid event history');
    let cash=m.initialCash, done=0, buys=0, sells=0, peak=cash, maxDrawdown=0;
    const positions=record(()=>0), prices=record(s=>m.markets[s].candles[32][1]);
    const benchmark=record(s=>m.initialCash/symbols.length/(prices[s]*(1+slippage))*(1-fee));
    const equity=()=>cash+symbols.reduce((sum,s)=>sum+positions[s]*prices[s],0);
    const buyAndHold=()=>symbols.reduce((sum,s)=>sum+benchmark[s]*prices[s],0);
    const currentRisk=(i:number)=>riskView({cash,positions:record(s=>({valueUSDT:positions[s]*m.markets[s].candles[i-1][4]}))},m.maxBuy);
    const summary=()=>({risk:m.risk??'off',riskLimited:events.filter(e=>e.note.startsWith('Risk:')).length,memory:m.memory??false,analytics:m.analytics??'raw',provider:m.provider,model:m.model,symbols,start:new Date(m.start).toISOString(),requestedEnd:new Date(m.end).toISOString(),evaluatedUntil:new Date(m.start+done*step).toISOString(),iterations:done,plannedIterations:m.count,complete:done===m.count,cash,positions:{...positions},equity:equity(),pnlPct:(equity()/m.initialCash-1)*100,buyAndHold:buyAndHold(),buyAndHoldPct:(buyAndHold()/m.initialCash-1)*100,maxDrawdownPct:maxDrawdown*100,buys,sells,fee,slippage});
    function apply(d: MultiDecision): Event {
      const i=32+done;
      if (!['BUY','SELL','HOLD'].includes(d.action) || typeof d.reason!=='string' || (d.action==='HOLD' ? d.symbol!==null : !symbols.includes(d.symbol as Symbol))) throw new Error('Invalid decision');
      let filled=false, note='';
      if (d.action!=='HOLD') {
        const s=d.symbol as Symbol, {candles,rules}=m.markets[s], open=candles[i][1];
        if (d.action==='BUY') { const original=Math.min(m.maxBuy,cash*0.99), cap=m.risk?buyCap(currentRisk(i),s):original; const spend=floorTo(cap,rules.quotePrecision); if(spend>0 && spend>=Number(rules.minOrderAmt)){cash-=spend;positions[s]+=spend/(open*(1+slippage))*(1-fee);filled=true;buys++;if(m.risk && cap<original-1e-8)note='Risk: reduced purchase';} else note=m.risk&&cap<original-1e-8?'Risk: reserve or concentration limit / minimum order':'Insufficient cash / minimum order'; }
        else { const qty=floorTo(positions[s]*0.999,rules.basePrecision), value=qty*open*(1-slippage); if(qty>0 && value>=Number(rules.minOrderAmt)){positions[s]-=qty;cash+=value*(1-fee);filled=true;sells++;} else note='No sellable position / minimum order'; }
      }
      for(const s of symbols) prices[s]=m.markets[s].candles[i][4];
      peak=Math.max(peak,equity());maxDrawdown=Math.max(maxDrawdown,(peak-equity())/peak);done++;
      return {action:d.action,symbol:d.symbol,reason:d.reason,at:new Date(m.start+(done-1)*step).toISOString(),filled,note,cash,equity:equity(),positions:{...positions},buyAndHold:buyAndHold()};
    }
    for(const e of events) { const restored=apply(e); if(JSON.stringify(restored)!==JSON.stringify(e)) throw new Error('Saved event does not match replay'); }
    const persist=()=>{atomic(path,{manifest:m,events});atomic(`${folder}/summary.json`,summary());};
    persist(); console.log(`Multi backtest only. ${m.provider}/${m.model} [${m.analytics??'raw'}${m.memory?'+memory-v1':''}${m.risk?'+risk-v1':''}]. ${done}/${m.count}. ${folder}`);
    if(done<m.count) checkProvider(m.provider);
    while(done<m.count){
      const i=32+done, markets=record<Market>(s=>{const candles=m.markets[s].candles.slice(i-32,i),price=candles[candles.length-1][4];return {price,bid:price*(1-slippage),ask:price*(1+slippage),candles};});
      const portfolio={cash,positions:record(s=>({quantity:positions[s],valueUSDT:positions[s]*markets[s].price}))};
      const recent: MemoryEntry[] = m.memory ? events.slice(-8).map((e,j,tail) => {
        const idx=events.length-tail.length+j, prev=events[idx-1];
        const entry:MemoryEntry={at:e.at,action:e.action,symbol:e.symbol,reason:e.reason.slice(0,200),outcome:e.filled?'simulated fill':e.note||'HOLD',cashAfter:e.cash};
        if(e.filled && e.symbol){
          const symbol=e.symbol as Symbol, open=m.markets[symbol].candles[32+idx][1];
          entry.executionPrice=open*(e.action==='BUY'?1+slippage:1-slippage);
          entry.quantity=Math.abs(e.positions[symbol]-(prev?.positions[symbol]??0));
          entry.valueUSDT=Math.abs(e.cash-(prev?.cash??m.initialCash));
        }
        return entry;
      }) : [];
      const d=await decideMulti(markets,portfolio,m.provider,'historical',m.analytics??'raw',m.memory?tradeMemory(recent,markets):undefined,m.risk?currentRisk(i):undefined);const e=apply(d);events.push(e);persist();
      console.log(`[${done}/${m.count}] ${e.at} ${e.action} ${e.symbol??''} ${e.filled?`FILLED${e.note?' ('+e.note+')':''}`:e.note} | ${e.equity.toFixed(4)} USDT | ${e.reason}`);
    }
    console.log('Multi backtest finished:',summary());
  } finally {cleanup();process.removeListener('exit',cleanup);process.removeListener('SIGINT',onInt);process.removeListener('SIGTERM',onTerm);}
}
main().catch(e=>{console.error('Multi backtest stopped:',e instanceof Error?e.message:e);process.exitCode=1;});
