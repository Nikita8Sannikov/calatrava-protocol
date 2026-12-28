// v0.37: independent prospective PAPER arena. Public Kraken endpoints only.
import { mkdir, readFile, rename, rmdir, writeFile } from 'node:fs/promises';
import { resolve, join } from 'node:path';
import { pathToFileURL } from 'node:url';
import { createHash } from 'node:crypto';

export const BAR=900_000, DAY=86_400_000, DURATION=365*DAY, INITIAL_BTC=.0011;
export const FEE=.001, SLIP=.0005, DEADBAND=.10;
const DEFAULT={fast:50,slow:200,band:.02,vol_floor:.01,exit:'none',sizing:'full',split:.5};
// Frozen v0.34 1000 trials/family winners, as printed in the user's log;
// plus all matched baselines/overlays from v0.36. No online optimization.
const winners={
  cross:{fast:40,slow:160,exit:'take',threshold:.5,sizing:'vol',cap:1,vol_target:.02},
  band:{fast:95,band:.035,exit:'take',threshold:.5,sizing:'vol',cap:1,vol_target:.03},
  volatility:{fast:100,vol_floor:.02,exit:'take',threshold:.5},
  adaptive:{fast:10,slow:290,band:.05,split:.9},
};
const config=(id,family,overrides={})=>Object.freeze({id,family,...DEFAULT,...overrides});
export const CONFIGS=Object.freeze([
  ...['cross','band','volatility','adaptive'].flatMap(f=>[config(f+'-baseline',f),config(f+'-optimized',f,winners[f])]),
  config('holdBTC-baseline','holdBTC'),config('holdUSDT-baseline','holdUSDT'),
  ...['band','volatility'].flatMap(f=>[config(f+'-stop5',f,{exit:'stop',threshold:.05}),config(f+'-vol2-stop5',f,{exit:'stop',threshold:.05,sizing:'vol',cap:1,vol_target:.02})]),
]);
export const CONFIG_HASH=createHash('sha256').update(JSON.stringify(CONFIGS)).digest('hex');
const PERIODS=[...new Set(CONFIGS.flatMap(p=>[p.fast,p.slow]))];
const finite=n=>typeof n==='number'&&Number.isFinite(n);
const nonnegative=n=>finite(n)&&n>=0;
const positive=n=>finite(n)&&n>0;
const int=n=>Number.isSafeInteger(n)&&n>=0;
const boundary=(t,step)=>Math.floor(t/step)*step;
const fail=(msg)=>{throw new Error(msg);};
const near=(a,b)=>Math.abs(a-b)<=1e-8*Math.max(1,Math.abs(a),Math.abs(b));
const floorTo=(x,unit)=>Math.floor(x/unit+1e-9)*unit;
const equity=(a,price)=>a.cash+a.btc*price;
const aggregate=(accounts,price)=>accounts.reduce((v,a)=>v+equity(a,price),0);

export function validateDays(rows,day){
  if(!Array.isArray(rows)||rows.length<300||rows.at(-1)?.at!==day||rows.some((r,i)=>!r||!int(r.at)||r.at%DAY||!positive(r.close)||(i>0&&r.at!==rows[i-1].at+DAY)))fail('Invalid/missing UTC daily closes (need 300+)');
}
export function mergeDays(previous,rows,day){
  validateDays(rows,day);
  if(!previous.length)return rows.map(x=>({...x}));
  validateDays(previous,previous.at(-1).at);
  const old=new Map(previous.map(x=>[x.at,x.close]));
  const last=previous.at(-1).at;
  if(last>day||!rows.some(x=>x.at===last))fail('Daily history overlap missing; no reseed');
  for(const r of rows)if(old.has(r.at)&&old.get(r.at)!==r.close)fail('Previously saved daily close changed');
  const merged=[...previous,...rows.filter(r=>r.at>last).map(x=>({...x}))];validateDays(merged,day);return merged;
}
export function features(rows){
  validateDays(rows,rows.at(-1)?.at);
  const ema={};
  for(const n of PERIODS){let v=rows.slice(0,n).reduce((s,x)=>s+x.close,0)/n;for(let i=n;i<rows.length;i++)v+=2/(n+1)*(rows[i].close-v);ema[n]=v;}
  const closes=rows.slice(-21).map(x=>x.close),ret=closes.slice(1).map((x,i)=>x/closes[i]-1);
  const mean=ret.reduce((a,b)=>a+b,0)/20;
  const vol=Math.sqrt(ret.reduce((a,b)=>a+(b-mean)**2,0)/20);
  return {close:closes.at(-1),ema,vol};
}
function sleeveFamilies(p){return p.family==='adaptive'?['cross','band']:[p.family];}
function target(f,p,s,old){
  if(f==='holdBTC')return true;if(f==='holdUSDT')return false;
  const x=f==='cross'?s.ema[p.fast]/s.ema[p.slow]-1:s.close/s.ema[p.fast]-1;
  const b=f==='cross'?0:f==='volatility'?Math.max(p.vol_floor,s.vol):p.band;
  return x>b?true:x< -b?false:old;
}
function sleeve(btc,price){return {btc,cash:0,target:true,entry:price,high:price,locked:false,pending:false,fees:0,slippage:0,buys:0,sells:0,skips:0,riskExits:0,riskSignals:0};}
function mark(p,price){const v=aggregate(p.accounts,price);p.peak=Math.max(p.peak,v);p.dd=Math.max(p.dd,100*(1-v/p.peak));return v;}
function fresh(m){return {version:'finalists-live-v1',configHash:CONFIG_HASH,configs:CONFIGS,market:'kraken-spot-XBTUSDT',intervalMs:BAR,durationMs:DURATION,fee:FEE,slippage:SLIP,initialBTC:INITIAL_BTC,initialUSDT:INITIAL_BTC*m.price,initialPrice:m.price,startedAt:m.at,lastSlot:null,lastDecisionDay:null,closedDays:[],missedSlots:0,missedDays:0,history:[],events:[],stats:{},portfolios:Object.fromEntries(CONFIGS.map(p=>[p.id,{accounts:(p.family==='adaptive'?[p.split,1-p.split]:[1]).map(w=>sleeve(INITIAL_BTC*w,m.price)),peak:INITIAL_BTC*m.price,dd:0}]))};}
function validateMarket(m){
  if(!m||!int(m.at)||!positive(m.price)||!positive(m.bid)||!positive(m.ask)||m.bid>m.ask||!positive(m.close)||m.closedAt!==boundary(m.at,BAR)||!positive(m.minOrder)||!positive(m.minQty)||!positive(m.baseStep)||!positive(m.quoteStep))fail('Invalid or stale BTC/USDT market snapshot');
}
// The rebalance solves for the intended weight after cost. For full allocation,
// mirror the backtest cash/quantity rounding. Never submit a real order.
function rebalance(a,m,w,{full=false,force=false}={}){
  const v=equity(a,m.price), delta=w*v-a.btc*m.price;
  if(Math.abs(delta)<1e-10)return null;
  const buy=delta>0,quote=buy?m.ask:m.bid,fill=quote*(1+(buy?SLIP:-SLIP));
  if(w>0&&w<1&&!force&&Math.abs(delta)/v<DEADBAND)return null;
  let raw;
  if(buy){const budget=floorTo(a.cash/(1+FEE),m.quoteStep)/fill;raw=full?budget:Math.min(delta/(m.price+w*(fill*(1+FEE)-m.price)),budget);}
  else raw=w===0?a.btc:Math.min(-delta/(m.price-w*(m.price-fill*(1-FEE))),a.btc);
  const qty=floorTo(raw,m.baseStep),value=qty*fill,fee=value*FEE;
  if(qty<=0)return null; // rounding dust, not an order
  if(qty<m.minQty||value<m.minOrder||(buy&&value+fee>a.cash+1e-9)){a.skips++;return {action:buy?'BUY':'SELL',outcome:'minimum-or-balance',quantity:qty,price:fill};}
  if(buy){a.cash=Math.max(0,a.cash-value-fee);a.btc+=qty;a.buys++;}else{a.btc=Math.max(0,a.btc-qty);a.cash+=value-fee;a.sells++;}
  a.fees+=fee;a.slippage+=qty*Math.abs(fill-quote);
  return {action:buy?'BUY':'SELL',outcome:'simulated fill',quantity:qty,price:fill,fee};
}
function stepSleeve(a,p,f,m,s,daily,first){
  if(f==='holdBTC'||(f==='holdUSDT'&&!first))return null;
  if(daily){a.target=target(f,p,s,a.target);if(!a.target)a.locked=false;}
  if(!first&&p.exit!=='none'&&a.entry!==null&&!a.pending){
    a.high=Math.max(a.high,m.close);
    const k=p.threshold;
    if(p.exit==='stop'?m.close<=a.entry*(1-k):p.exit==='take'?m.close>=a.entry*(1+k):m.close<=a.high*(1-k)){a.pending=true;a.riskSignals++;}
  }
  if(a.pending){
    const r=rebalance(a,m,0,{full:true});
    if(r?.outcome==='simulated fill'){a.riskExits++;a.pending=false;a.locked=a.target;a.entry=a.high=null;}
    return r?{...r,reason:p.exit}:null;
  }
  if(!daily)return null;
  let w=a.locked||!a.target?0:1;
  if(w&&p.sizing!=='full'){w=p.cap;if(p.sizing==='vol'&&s.vol>0)w=Math.min(w,p.vol_target/s.vol);}
  const before=a.btc, exceeds=p.sizing!=='full'&&p.cap<1&&a.btc*m.price/equity(a,m.price)>p.cap+1e-9;
  const r=rebalance(a,m,w,{full:p.sizing==='full',force:exceeds});
  if(r?.outcome==='simulated fill'){
    if(a.btc<m.baseStep)a.entry=a.high=null;
    else if(a.btc>before){a.entry=a.entry===null?m.price:(before*a.entry+(a.btc-before)*m.price)/a.btc;a.high=a.high===null?m.price:Math.max(m.price,a.high);}
  }
  return r?{...r,reason:f==='holdUSDT'?'initial conversion':'daily target',weight:w}:null;
}
export function validateState(q){
  const bad=()=>fail('Invalid finalists state/config; preserve existing file');
  if(!q||q.version!=='finalists-live-v1'||q.configHash!==CONFIG_HASH||JSON.stringify(q.configs)!==JSON.stringify(CONFIGS)||q.market!=='kraken-spot-XBTUSDT'||q.intervalMs!==BAR||q.durationMs!==DURATION||q.initialBTC!==INITIAL_BTC||q.fee!==FEE||q.slippage!==SLIP||!int(q.startedAt)||!positive(q.initialPrice)||!near(q.initialUSDT,q.initialPrice*INITIAL_BTC)||!int(q.lastSlot)||!int(q.lastDecisionDay)||!int(q.missedSlots)||!int(q.missedDays)||!Array.isArray(q.history)||!q.history.length||!Array.isArray(q.events))bad();
  validateDays(q.closedDays,q.lastDecisionDay);
  const last=q.history.at(-1);
  if(q.history[0]?.[1]!==q.startedAt||last?.[0]!==q.lastSlot||boundary(last[1],DAY)!==q.lastDecisionDay||last[1]>=q.startedAt+DURATION||q.missedSlots!==q.lastSlot-q.history[0][0]+1-q.history.length)bad();
  for(const [i,h] of q.history.entries())if(!Array.isArray(h)||h.length!==4+CONFIGS.length||!int(h[0])||!int(h[1])||Math.floor(h[1]/BAR)!==h[0]||!positive(h[2])||!positive(h[3])||h.slice(4).some(x=>!positive(x))||(i>0&&h[0]<=q.history[i-1][0]))bad();
  for(const [i,p] of CONFIGS.entries()){
    const a=q.portfolios?.[p.id],s=q.stats?.[p.id];
    if(!a||!positive(a.peak)||!nonnegative(a.dd)||a.dd>100||!Array.isArray(a.accounts)||a.accounts.length!==sleeveFamilies(p).length||a.accounts.some(x=>!x||![x.btc,x.cash,x.fees,x.slippage].every(nonnegative)||![x.buys,x.sells,x.skips,x.riskExits,x.riskSignals].every(int)||![x.target,x.locked,x.pending].every(v=>typeof v==='boolean')||!(x.entry===null?x.high===null:positive(x.entry)&&positive(x.high))||x.riskExits>x.riskSignals)||!s||!near(s.equity,last[4+i])||!near(s.equity,aggregate(a.accounts,last[2]))||!near(s.pnlPct,100*(s.equity/q.initialUSDT-1))||!near(s.maxDrawdownPct,a.dd))bad();
  }
}
export function advance(previous,m,days){
  validateMarket(m);
  if(previous)validateState(previous);
  const slot=Math.floor(m.at/BAR),day=boundary(m.at,DAY),first=!previous;
  if(previous&&(slot<=previous.lastSlot||m.at>=previous.startedAt+DURATION))fail('Duplicate, earlier or expired slot');
  const q=previous?structuredClone(previous):fresh(m),daily=first||day>q.lastDecisionDay;
  if(daily){q.closedDays=mergeDays(q.closedDays,days,day);if(!first)q.missedDays+=Math.max(0,(day-q.lastDecisionDay)/DAY-1);q.lastDecisionDay=day;}
  if(!first)q.missedSlots+=slot-q.lastSlot-1;
  const s=features(q.closedDays);
  for(const p of CONFIGS){
    const z=q.portfolios[p.id];mark(z,m.price);
    for(const [i,f] of sleeveFamilies(p).entries()){
      const r=stepSleeve(z.accounts[i],p,f,m,s,daily,first);
      if(r){q.events.push({slot,id:p.id,sleeve:i,...r});mark(z,m.price);}
      if(first&&f==='holdUSDT'&&r?.outcome!=='simulated fill')fail('Cannot initialize cash benchmark');
    }
    const value=mark(z,m.price),sum=k=>z.accounts.reduce((n,x)=>n+x[k],0);
    q.stats[p.id]={equity:value,pnlPct:100*(value/q.initialUSDT-1),maxDrawdownPct:z.dd,btc:sum('btc'),cash:sum('cash'),fees:sum('fees'),slippage:sum('slippage'),buys:sum('buys'),sells:sum('sells'),skips:sum('skips'),riskExits:sum('riskExits'),riskSignals:sum('riskSignals')};
  }
  q.lastSlot=slot;q.history.push([slot,m.at,m.price,m.close,...CONFIGS.map(p=>q.stats[p.id].equity)]);validateState(q);return q;
}

const ROOT='https://api.kraken.com/0/public/';
export async function request(path,params){
  if(!['OHLC','Ticker','AssetPairs'].includes(path))fail('Public read-only endpoint required');
  const r=await fetch(ROOT+path+'?'+new URLSearchParams(params),{signal:AbortSignal.timeout(15000),redirect:'error'});
  if(!r.ok)fail(`Kraken ${path} HTTP ${r.status}`);
  const x=await r.json();if(!Array.isArray(x.error)||x.error.length||!x.result||typeof x.result!=='object')fail(`Kraken ${path}: ${JSON.stringify(x.error)}`);return x.result;
}
export function parseOHLC(result,interval,now){
  const pairs=Object.entries(result??{}).filter(([k])=>k!=='last');
  if(pairs.length!==1||!Array.isArray(pairs[0][1]))fail('Invalid Kraken OHLC pair');
  const step=interval*60_000,b=boundary(now,step),raw=pairs[0][1];
  if(raw.length<2||raw.some(r=>!Array.isArray(r)||r.length!==8)||Number(raw.at(-1)[0])*1000!==b)fail('Stale or incomplete Kraken OHLC');
  const rows=raw.slice(0,-1).map(r=>({at:Number(r[0])*1000+step,close:Number(r[4])}));
  if(rows.at(-1)?.at!==b||rows.some((r,i)=>!int(r.at)||r.at%step||!positive(r.close)||(i>0&&r.at!==rows[i-1].at+step)))fail('Noncontiguous Kraken OHLC');return rows;
}
export async function snapshot(previous,{get=request,clock=Date.now}={}){
  const start=clock(),day=boundary(start,DAY),needDaily=!previous||previous.lastDecisionDay!==day;
  const [info,ohlc,rawDaily]=await Promise.all([get('AssetPairs',{pair:'XBTUSDT'}),get('OHLC',{pair:'XBTUSDT',interval:'15',since:String(Math.floor(start/1000)-4*900)}),needDaily?get('OHLC',{pair:'XBTUSDT',interval:'1440'}):Promise.resolve(null)]);
  const entries=Object.entries(info).filter(([,v])=>v.altname==='XBTUSDT');if(entries.length!==1||entries[0][1].status!=='online')fail('BTC/USDT unavailable');
  const [key,r]=entries[0];const t=await get('Ticker',{pair:'XBTUSDT'}),tick=t[key]??t.XBTUSDT,at=clock();
  if(!tick||boundary(start,BAR)!==boundary(at,BAR)||at<start||at-start>60000)fail('Snapshot crossed slot or is delayed; retry next slot');
  const precision=n=>{if(!int(n)||n>12)fail('Invalid Kraken precision');return 10**-n;};
  const last=parseOHLC(ohlc,15,at).at(-1);
  const m={at,price:Number(tick.c?.[0]),bid:Number(tick.b?.[0]),ask:Number(tick.a?.[0]),close:last.close,closedAt:last.at,minOrder:Number(r.costmin),minQty:Number(r.ordermin),baseStep:precision(r.lot_decimals),quoteStep:precision(r.cost_decimals)};validateMarket(m);
  const days=needDaily?parseOHLC(rawDaily,1440,at):null;return {m,days};
}
export async function run(dir,{source=snapshot,clock=Date.now}={}){
  await mkdir(dir,{recursive:true});const lock=join(dir,'finalists.lock'),path=join(dir,'finalists.json');
  await mkdir(lock);try{
    let old=null;
    try{old=JSON.parse(await readFile(path,'utf8'));validateState(old);}catch(e){if(e.code!=='ENOENT')throw e;}
    const now=clock();if(old&&(now>=old.startedAt+DURATION||Math.floor(now/BAR)<=old.lastSlot)){console.log('Finalists: expired or slot already processed');return old;}
    const {m,days}=await source(old);if(old&&(m.at>=old.startedAt+DURATION||Math.floor(m.at/BAR)<=old.lastSlot))return old;
    const next=advance(old,m,days),tmp=path+'.tmp';await writeFile(tmp,JSON.stringify(next));await rename(tmp,path);
    console.log(`Finalists: ${new Date(m.at).toISOString()} | slot ${next.lastSlot} | missed ${next.missedSlots}`);console.table(Object.entries(next.stats).map(([id,s])=>({id,equity:s.equity.toFixed(4),pnl:s.pnlPct.toFixed(3),DD:s.maxDrawdownPct.toFixed(3),trades:s.buys+s.sells})));return next;
  }finally{await rmdir(lock);}
}
if(process.argv[1]&&import.meta.url===pathToFileURL(resolve(process.argv[1])).href){
  const opt=process.argv.find(x=>x.startsWith('--state-dir='));
  if(process.argv.length!==3||!opt||!opt.slice(12))fail('Usage: node src/finalists-live.mjs --state-dir=PATH');
  run(resolve(opt.slice(12))).catch(e=>{console.error(e.message);process.exitCode=1;});
}
