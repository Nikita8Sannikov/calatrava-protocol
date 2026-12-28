// Paper trading only: two independent half-sized sleeves, no rebalancing or transfers.
import { DAY, featuresFromClosedDays, getKrakenDailyCloses, targetFor } from './regime-daily.js';
import type { ClosedDay, Daily } from './regime-daily.js';
import { mergeClosedDays } from './regime-live.js';
import { INITIAL_BTC, newPortfolio, mark, execute, equity } from './tournament-core.js';
import type { Portfolio, Markets, Rules } from './tournament-core.js';
import type { MultiDecision } from './ai.js';

export const adaptiveNames = ['adaptiveTwoSleeves','crossEMA50_200','priceEMA50Band','holdBTC','holdUSDT'] as const;
export type AdaptiveName = typeof adaptiveNames[number];
const accountNames = ['slow','fast','holdBTC','holdUSDT','sleeveSlow','sleeveFast'] as const;
type Account = typeof accountNames[number];
const timing = ['slow','fast','sleeveSlow','sleeveFast'] as const;
type Timing = typeof timing[number];
const members: Record<AdaptiveName,readonly Account[]> = {adaptiveTwoSleeves:['sleeveSlow','sleeveFast'],crossEMA50_200:['slow'],priceEMA50Band:['fast'],holdBTC:['holdBTC'],holdUSDT:['holdUSDT']};
const record = <K extends string,T>(keys:readonly K[], f:(k:K)=>T)=>Object.fromEntries(keys.map(k=>[k,f(k)])) as Record<K,T>;
type Drawdown = {peak:number; peakBTC:number; maxDrawdownPct:number;maxDrawdownBtcPct:number};
type Stat = Drawdown & {equity:number;equityBTC:number;pnlPct:number;pnlBtcPct:number;cash:number;btc:number;fees:number;slippageCost:number;buys:number;sells:number};
export type AdaptiveState = {
  version:'adaptive-live-v1';startedAt:string;initialBTC:number;initialUSDT:number;initialBTCPrice:number;lastSlot:number;lastDecisionDay:number;
  closedDays:ClosedDay[];targets:Record<Timing,boolean>;accounts:Record<Account,Portfolio>;drawdown:Drawdown;
  stats:Record<AdaptiveName,Stat>;
  history:{slot:number;at:string;price:number;equities:Record<AdaptiveName,number>}[];
  daily:{slot:number;at:string;day:number;missedDays:number;signal:Daily;targets:Record<Timing,boolean>;outcomes:Record<Account,ReturnType<typeof execute>>}[];
};
const boundary=(now:number)=>Math.floor(now/DAY)*DAY;
const finite=(n:unknown):n is number=>typeof n==='number'&&Number.isFinite(n)&&n>=0;
const hold=(reason:string):MultiDecision=>({action:'HOLD',symbol:null,reason});
const order=(action:'BUY'|'SELL',reason:string):MultiDecision=>({action,symbol:'BTCUSDT',reason});
function account(price:number,half:boolean){const p=newPortfolio(price);if(half){p.positions.BTCUSDT=INITIAL_BTC/2;p.peak/=2;p.peakBTC/=2;}return p;}
function markAll(q:AdaptiveState,m:Markets){
  for(const k of accountNames)mark(q.accounts[k],m);
  const value=equity(q.accounts.sleeveSlow,m)+equity(q.accounts.sleeveFast,m), btc=value/m.BTCUSDT.price, d=q.drawdown;
  d.peak=Math.max(d.peak,value);d.peakBTC=Math.max(d.peakBTC,btc);
  d.maxDrawdownPct=Math.max(d.maxDrawdownPct,100*(1-value/d.peak));d.maxDrawdownBtcPct=Math.max(d.maxDrawdownBtcPct,100*(1-btc/d.peakBTC));
}
function statistics(q:AdaptiveState,m:Markets):Record<AdaptiveName,Stat>{
  return record(adaptiveNames,k=>{
    const ps=members[k].map(n=>q.accounts[n]);const sum=(f:(p:Portfolio)=>number)=>ps.reduce((s,p)=>s+f(p),0);
    const value=sum(p=>equity(p,m)), btc=value/m.BTCUSDT.price, d=k==='adaptiveTwoSleeves'?q.drawdown:ps[0];
    return {equity:value,equityBTC:btc,pnlPct:100*(value/q.initialUSDT-1),pnlBtcPct:100*(btc/INITIAL_BTC-1),cash:sum(p=>p.cash),btc:sum(p=>p.positions.BTCUSDT),fees:sum(p=>p.fees),slippageCost:sum(p=>p.slippageCost),buys:sum(p=>p.buys),sells:sum(p=>p.sells),peak:d.peak,peakBTC:d.peakBTC,maxDrawdownPct:d.maxDrawdownPct,maxDrawdownBtcPct:d.maxDrawdownBtcPct};
  });
}
export function validateAdaptive(q:AdaptiveState,parentSlot:number|null){
  const bad=()=>{throw new Error('Invalid adaptive state; preserve tournament data');};
  if(!q||q.version!=='adaptive-live-v1'||q.initialBTC!==INITIAL_BTC||!finite(q.initialBTCPrice)||q.initialBTCPrice<=0||!finite(q.initialUSDT)||Math.abs(q.initialUSDT-INITIAL_BTC*q.initialBTCPrice)>1e-8||!Number.isFinite(Date.parse(q.startedAt))||!Number.isSafeInteger(q.lastSlot)||parentSlot===null||q.lastSlot>parentSlot||!Array.isArray(q.closedDays)||q.closedDays.length<200||q.closedDays.at(-1)?.at!==q.lastDecisionDay||!Array.isArray(q.history)||!q.history.length||q.history[0].at!==q.startedAt||q.history.at(-1)?.slot!==q.lastSlot||!Array.isArray(q.daily)||!q.daily.length||q.daily.at(-1)?.day!==q.lastDecisionDay||!q.drawdown||!Object.values(q.drawdown).every(finite))bad();
  featuresFromClosedDays(q.closedDays);
  for(const [i,h] of q.history.entries())if(!Number.isSafeInteger(h.slot)||!Number.isFinite(Date.parse(h.at))||!finite(h.price)||h.price<=0||!adaptiveNames.every(k=>finite(h.equities?.[k]))||(i>0&&(h.slot<=q.history[i-1].slot||Date.parse(h.at)<Date.parse(q.history[i-1].at))))bad();
  const slots=new Map(q.history.map(h=>[h.slot,h.at]));
  for(const [i,h] of q.daily.entries())if(h.at!==slots.get(h.slot)||h.day!==boundary(Date.parse(h.at))||!h.signal||!Number.isSafeInteger(h.missedDays)||h.missedDays<0||(i>0&&h.day<=q.daily[i-1].day)||!timing.every(k=>typeof h.targets?.[k]==='boolean')||!accountNames.every(k=>h.outcomes?.[k]))bad();
  if(!timing.every(k=>typeof q.targets?.[k]==='boolean'&&q.targets[k]===q.daily.at(-1)!.targets[k]))bad();
  for(const k of accountNames){const p=q.accounts?.[k];if(!p||!p.positions||!Array.isArray(p.memory)||![p.cash,p.positions.BTCUSDT,p.fees,p.slippageCost,p.buys,p.sells,p.peak,p.peakBTC,p.maxDrawdownPct,p.maxDrawdownBtcPct].every(finite)||p.positions.ETHUSDT!==0||p.positions.SOLUSDT!==0)bad();}
  for(const k of adaptiveNames){const s=q.stats?.[k];if(!s||!Object.values(s).every(Number.isFinite)||s.equity!==q.history.at(-1)!.equities[k])bad();}
}
export async function advanceAdaptive(previous:AdaptiveState|undefined,m:Markets,r:Rules,at:string,slot:number,source:(now:number)=>Promise<ClosedDay[]>=getKrakenDailyCloses):Promise<AdaptiveState>{
  const now=Date.parse(at),day=boundary(now),price=m.BTCUSDT.price;
  if(!Number.isFinite(now)||!Number.isSafeInteger(slot)||!finite(price)||price<=0)throw new Error('Invalid adaptive snapshot');
  if(previous){validateAdaptive(previous,previous.lastSlot);if(slot<=previous.lastSlot||now<Date.parse(previous.history.at(-1)!.at))throw new Error('Duplicate or earlier adaptive step');}
  const due=!previous||day>previous.lastDecisionDay;
  const days=due?mergeClosedDays(previous?.closedDays??[],await source(now),day):previous!.closedDays;
  const q:AdaptiveState=previous?structuredClone(previous):{version:'adaptive-live-v1',startedAt:at,initialBTC:INITIAL_BTC,initialUSDT:INITIAL_BTC*price,initialBTCPrice:price,lastSlot:slot,lastDecisionDay:day,closedDays:days,targets:record(timing,()=>true),accounts:record(accountNames,k=>account(price,k.startsWith('sleeve'))),drawdown:{peak:INITIAL_BTC*price,peakBTC:INITIAL_BTC,maxDrawdownPct:0,maxDrawdownBtcPct:0},stats:{} as AdaptiveState['stats'],history:[],daily:[]};
  markAll(q,m);
  if(due){
    const signal=featuresFromClosedDays(days).get(day)!;
    const missedDays=previous?Math.max(0,(day-previous.lastDecisionDay)/DAY-1):0;
    q.closedDays=days;q.lastDecisionDay=day;
    for(const k of timing){const name=k==='slow'||k==='sleeveSlow'?'crossEMA50_200':'priceEMA50Band';const t=targetFor(name,signal,q.targets[k]);if(t===undefined)throw new Error('Incomplete adaptive indicators');q.targets[k]=t;}
    const outcomes=record(accountNames,k=>{
      const p=q.accounts[k];let d=hold('Already allocated to daily target');
      if(k==='holdBTC')d=hold('Passive BTC');else if(k==='holdUSDT')d=previous?hold('Passive USDT'):order('SELL','Initial BTC to USDT conversion');
      else if(q.targets[k]&&p.cash>=Number(r.BTCUSDT.minOrderAmt))d=order('BUY','Daily regime: BTC');else if(!q.targets[k]&&p.positions.BTCUSDT>0)d=order('SELL','Daily regime: cash');
      const fill=execute(p,d,m,r,at,p.cash);markAll(q,m);return fill;
    });
    if(!previous&&outcomes.holdUSDT.outcome!=='simulated fill')throw new Error('Cannot initialize adaptive USDT benchmark');
    q.daily.push({slot,at,day,missedDays,signal,targets:{...q.targets},outcomes});
  }
  q.lastSlot=slot;q.stats=statistics(q,m);q.history.push({slot,at,price,equities:record(adaptiveNames,k=>q.stats[k].equity)});
  return q;
}
