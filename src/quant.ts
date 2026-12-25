import { indicators } from './indicators.js';
import { symbols, INITIAL_BTC, newPortfolio, execute, mark } from './tournament-core.js';
import type { Symbol, Portfolio, Markets, Rules } from './tournament-core.js';
import type { MultiDecision } from './ai.js';

export const quantNames = ['meanReversion', 'momentum', 'holdBTC', 'holdUSDT'] as const;
export type QuantName = typeof quantNames[number];
export type QuantStrategy = 'meanReversion' | 'momentum';
export const QUANT_VERSION = 'quant-v1' as const;
export const quantParameters = { meanReversion: { entryRsi: 30, entryMovePct: -1, exitRsi: 55 }, momentum: { breakoutCandles: 12, exitEma: 21 } } as const;
const hold = (reason: string): MultiDecision => ({action:'HOLD',symbol:null,reason});
const order = (action: 'BUY'|'SELL', symbol: Symbol, reason: string): MultiDecision => ({action,symbol,reason});
const record = <T>(f:(n:QuantName)=>T) => Object.fromEntries(quantNames.map(n=>[n,f(n)])) as Record<QuantName,T>;
const fmt = (n:number) => n.toFixed(2);

export function quantSignals(markets: Markets, at: string) {
  const now = Date.parse(at);
  if (!Number.isFinite(now)) throw new Error('Invalid quant timestamp');
  return Object.fromEntries(symbols.map(s=>{
    const c = markets[s].candles;
    const i = indicators(c); // requires >=26 contiguous 15-minute candles
    const last = c.at(-1)!;
    if (last[0]+900_000>now || now-(last[0]+900_000)>=900_000) throw new Error(`Unclosed or stale quant candle: ${s}`);
    const close = last[4], prev = c.at(-2)![4];
    const high = Math.max(...c.slice(-13,-1).map(k=>k[2]));
    if (prev<=0 || high<=0 || i.rsi14===null) throw new Error(`Invalid quant signals: ${s}`);
    return [s,{close,rsi:i.rsi14,ema21:i.ema21,movePct:100*(close/prev-1),breakoutPct:100*(close/high-1)}];
  })) as Record<Symbol,{close:number;rsi:number;ema21:number;movePct:number;breakoutPct:number}>;
}
type Signals = ReturnType<typeof quantSignals>;

// Use the existing execution simulator on an independent copy to check minimum orders,
// available funds and rounding. Never mutate the real virtual portfolio during screening.
function executable(p:Portfolio,d:MultiDecision,m:Markets,r:Rules,at:string) {
  return execute({...p,positions:{...p.positions},memory:[...p.memory]},d,m,r,at).outcome==='simulated fill';
}
export function quantDecision(strategy:QuantStrategy,p:Portfolio,m:Markets,r:Rules,at:string,signals=quantSignals(m,at)):MultiDecision {
  const held = symbols.filter(s=>executable(p,order('SELL',s,'screen'),m,r,at));
  const q = quantParameters;
  const exit = held.filter(s=>strategy==='meanReversion'?signals[s].rsi>=q.meanReversion.exitRsi:signals[s].close<signals[s].ema21);
  // Exits before entries. Choose the strongest exit signal deterministically.
  exit.sort((a,b)=>strategy==='meanReversion'?signals[b].rsi-signals[a].rsi:(signals[a].close/signals[a].ema21)-(signals[b].close/signals[b].ema21));
  if(exit.length) {
    const s=exit[0], x=signals[s];
    return order('SELL',s,strategy==='meanReversion'?`RSI ${fmt(x.rsi)} >= 55: выход из позиции`:`Закрытие ${fmt(x.close)} ниже EMA21 ${fmt(x.ema21)}: выход из тренда`);
  }
  const candidates = symbols.filter(s=>!held.includes(s) && (strategy==='meanReversion'
    ? signals[s].rsi<=q.meanReversion.entryRsi && signals[s].movePct<=q.meanReversion.entryMovePct
    : signals[s].breakoutPct>0 && signals[s].close>signals[s].ema21));
  candidates.sort((a,b)=>strategy==='meanReversion'?signals[a].rsi-signals[b].rsi || signals[a].movePct-signals[b].movePct:signals[b].breakoutPct-signals[a].breakoutPct);
  for(const s of candidates) {
    const x=signals[s];
    const d=order('BUY',s,strategy==='meanReversion'?`RSI ${fmt(x.rsi)}, свеча ${fmt(x.movePct)}%: возврат к среднему`:`Закрытие выше предыдущего 3ч максимума на ${fmt(x.breakoutPct)}%, выше EMA21`);
    if(executable(p,d,m,r,at))return d;
  }
  return hold(candidates.length?'Сигнал есть, но нет доступного объёма/USDT':'Нет сигнала входа или выхода');
}
function stats(p:Portfolio,m:Markets,initialUSDT:number) {
  const equity=mark(p,m), equityBTC=equity/m.BTCUSDT.price;
  return {equity,equityBTC,pnlPct:100*(equity/initialUSDT-1),pnlBtcPct:100*(equityBTC/INITIAL_BTC-1),cash:p.cash,positions:{...p.positions},fees:p.fees,slippageCost:p.slippageCost,buys:p.buys,sells:p.sells,maxDrawdownPct:p.maxDrawdownPct,maxDrawdownBtcPct:p.maxDrawdownBtcPct};
}
export type QuantStep = {slot:number;at:string;signals:Signals;decisions:Record<QuantName,MultiDecision>;outcomes:Record<QuantName,ReturnType<typeof execute>>;stats:Record<QuantName,ReturnType<typeof stats>>};
export type QuantState = {version:typeof QUANT_VERSION;startedAt:string;initialBTC:number;initialUSDT:number;initialBTCPrice:number;lastSlot:number;portfolios:Record<QuantName,Portfolio>;history:QuantStep[]};
export function validateQuant(q:QuantState,parentLastSlot:number|null) {
  if(!q||q.version!==QUANT_VERSION||q.initialBTC!==INITIAL_BTC||!Number.isFinite(Date.parse(q.startedAt))||!Number.isFinite(q.initialBTCPrice)||q.initialBTCPrice<=0||!Number.isFinite(q.initialUSDT)||Math.abs(q.initialUSDT-INITIAL_BTC*q.initialBTCPrice)>1e-8||!Array.isArray(q.history)||!q.history.length||q.history[0].at!==q.startedAt||q.history.at(-1)?.slot!==q.lastSlot||(parentLastSlot===null||q.lastSlot>parentLastSlot)||q.history.some((h,i)=>!Number.isInteger(h.slot)||(i>0&&h.slot<=q.history[i-1].slot)))throw new Error('Invalid quant state; do not reset tournament data');
  for(const n of quantNames){const p=q.portfolios?.[n];if(!p||!p.positions||!Array.isArray(p.memory)||![p.cash,p.peak,p.peakBTC,p.maxDrawdownPct,p.maxDrawdownBtcPct,p.fees,p.slippageCost,p.buys,p.sells,...symbols.map(s=>p.positions[s])].every(v=>Number.isFinite(v)&&v>=0))throw new Error(`Invalid quant portfolio: ${n}`);}
}
export function advanceQuant(previous:QuantState|undefined,m:Markets,r:Rules,at:string,slot:number):QuantState {
  if(!Number.isInteger(slot))throw new Error('Invalid quant slot');
  if(previous){validateQuant(previous,previous.lastSlot);if(slot<=previous.lastSlot)throw new Error('Duplicate quant step');}
  const signals=quantSignals(m,at), initialBTCPrice=m.BTCUSDT.price;
  const q:QuantState=previous?structuredClone(previous):{version:QUANT_VERSION,startedAt:at,initialBTC:INITIAL_BTC,initialBTCPrice,initialUSDT:INITIAL_BTC*initialBTCPrice,lastSlot:slot,portfolios:record(()=>newPortfolio(initialBTCPrice)),history:[]};
  for(const n of quantNames)mark(q.portfolios[n],m);
  const decisions:QuantStep['decisions']={meanReversion:quantDecision('meanReversion',q.portfolios.meanReversion,m,r,at,signals),momentum:quantDecision('momentum',q.portfolios.momentum,m,r,at,signals),holdBTC:hold('Пассивное хранение исходных BTC'),holdUSDT:previous?hold('Пассивное хранение USDT'):order('SELL','BTCUSDT','Начальная конвертация BTC в USDT')};
  const outcomes=record(n=>execute(q.portfolios[n],decisions[n],m,r,at));
  if(!previous&&outcomes.holdUSDT.outcome!=='simulated fill')throw new Error('Cannot initialize quant USDT benchmark');
  const report=record(n=>stats(q.portfolios[n],m,q.initialUSDT));
  q.lastSlot=slot;q.history.push({slot,at,signals,decisions,outcomes,stats:report});
  return q;
}
