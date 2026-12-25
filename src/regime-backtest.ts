import { readFileSync, writeFileSync, mkdirSync } from 'node:fs';
import { dirname } from 'node:path';
import { pathToFileURL } from 'node:url';
import { periods, snapshot, validateHistory } from './portfolio-backtest.js';
import type { History } from './portfolio-backtest.js';
import { quantSignals } from './quant.js';
import { symbols, INITIAL_BTC, FEE, SLIPPAGE, newPortfolio, execute, equity, mark } from './tournament-core.js';
import type { Markets, Portfolio, Rules, Symbol } from './tournament-core.js';
import type { MultiDecision } from './ai.js';
const BAR=900_000, DAY=96*BAR, SIX=24*BAR;
const names=['holdBTC','holdUSDT','priceEMA20','priceEMA50Band','crossEMA20_50','crossEMA50_200','volatilityEMA50','adaptiveFixed10','adaptivePct25'] as const;
type Name=typeof names[number];
type Regime='bull'|'bear'|'sideways'|'warmup';
type Daily={close:number;ema20?:number;ema50?:number;ema200?:number;vol20?:number;days:number};
const hold=(reason:string):MultiDecision=>({action:'HOLD',symbol:null,reason});
const order=(action:'BUY'|'SELL',symbol:Symbol,reason:string):MultiDecision=>({action,symbol,reason});
const round=(x:number)=>Number(x.toFixed(8));
// Key is the first timestamp at which the entire UTC day is closed.
// No partially completed daily candle is ever used by the regime decision.
export function dailyFeatures(h:History):Map<number,Daily>{
  const output=new Map<number,Daily>();
  const closes:number[]=[],returns:number[]=[];
  const periods=[20,50,200] as const;
  const ema:Partial<Record<typeof periods[number],number>>={};
  const rows=h.BTCUSDT;
  for(let i=95;i<rows.length;i++){
    const t=rows[i][0]+BAR;
    if(t%DAY!==0||rows[i-95][0]!==t-DAY)continue;
    const close=rows[i][4],prev=closes.at(-1);
    if(prev!==undefined)returns.push(close/prev-1);
    closes.push(close);
    for(const n of periods){
      if(closes.length===n)ema[n]=closes.slice(-n).reduce((a,b)=>a+b,0)/n;
      else if(ema[n]!==undefined)ema[n]=ema[n]!+2/(n+1)*(close-ema[n]!);
    }
    const rr=returns.slice(-20),avg=rr.reduce((a,b)=>a+b,0)/Math.max(1,rr.length);
    const vol20=rr.length===20?Math.sqrt(rr.reduce((a,b)=>a+(b-avg)**2,0)/20):undefined;
    output.set(t,{close,ema20:ema[20],ema50:ema[50],ema200:ema[200],vol20,days:closes.length});
  }
  return output;
}
export function marketRegime(d:Daily|undefined):Regime{
  if(d?.ema20===undefined||d.ema50===undefined)return 'warmup';
  const gap=d.ema20/d.ema50-1;
  return gap>.01?'bull':gap<-.01?'bear':'sideways';
}
// Hysteresis: inside a band, preserve the previous target instead of churning.
export function targetFor(n:Name,d:Daily|undefined,previous:boolean):boolean|undefined{
  if(!d)return undefined;
  let x:number,band=0;
  switch(n){
    case 'priceEMA20':if(d.ema20===undefined)return undefined;x=d.close/d.ema20-1;break;
    case 'priceEMA50Band':if(d.ema50===undefined)return undefined;x=d.close/d.ema50-1;band=.02;break;
    case 'crossEMA20_50':if(d.ema20===undefined||d.ema50===undefined)return undefined;x=d.ema20/d.ema50-1;break;
    case 'crossEMA50_200':if(d.ema50===undefined||d.ema200===undefined)return undefined;x=d.ema50/d.ema200-1;break;
    case 'volatilityEMA50':if(d.ema50===undefined||d.vol20===undefined)return undefined;x=d.close/d.ema50-1;band=Math.max(.01,d.vol20);break;
    default:throw new Error('Not a timing strategy');
  }
  return x>band?true:x< -band?false:previous;
}
function executable(p:Portfolio,d:MultiDecision,m:Markets,r:Rules,at:string,budget:number){
  return execute(structuredClone(p),d,m,r,at,budget).outcome==='simulated fill';
}
function heldAssets(p:Portfolio,m:Markets,r:Rules,at:string){
  return symbols.filter(s=>executable(p,order('SELL',s,'screen'),m,r,at,0));
}
export function sidewaysDecision(p:Portfolio,m:Markets,r:Rules,at:string,signals:ReturnType<typeof quantSignals>,budget:number):MultiDecision{
  const held=heldAssets(p,m,r,at);
  const exits=held.filter(s=>signals[s].close<signals[s].ema21).sort((a,b)=>signals[a].close/signals[a].ema21-signals[b].close/signals[b].ema21);
  if(exits.length)return order('SELL',exits[0],'Sideways: close below EMA21');
  const candidates=symbols.filter(s=>!held.includes(s)&&signals[s].breakoutPct>0&&signals[s].close>signals[s].ema21).sort((a,b)=>signals[b].breakoutPct-signals[a].breakoutPct);
  for(const s of candidates){const d=order('BUY',s,'Sideways: Momentum breakout');if(executable(p,d,m,r,at,budget))return d;}
  return hold('Sideways: no executable signal');
}
type Account={name:Name;p:Portfolio;target:boolean;readyAt:string|null;exposureSum:number;cashExposureSum:number;turnover:number;skips:number;regimeBars:Record<Regime,number>};
export function simulateRegimes(h:History,start:number,end:number,halfSpread=.0001,minOrder=1){
  if(!Number.isFinite(halfSpread)||halfSpread<0||halfSpread>=.1||!Number.isFinite(minOrder)||minOrder<=0)throw new Error('Invalid execution assumptions');
  const base=h.BTCUSDT[0][0],a=(start-base)/BAR,b=(end-base)/BAR;
  if(!Number.isInteger(a)||!Number.isInteger(b)||a<32||b<=a||b>=h.BTCUSDT.length||start%DAY!==0||end%DAY!==0)throw new Error('Requested dates outside coverage or not UTC days');
  const rules=Object.fromEntries(symbols.map(s=>[s,{basePrecision:'0.00000001',quotePrecision:'0.000001',minOrderAmt:String(minOrder)}])) as Rules;
  const features=dailyFeatures(h),initialPrice=h.BTCUSDT[a][1],initialUSDT=INITIAL_BTC*initialPrice;
  const accounts:Account[]=names.map(name=>({name,p:newPortfolio(initialPrice),target:true,readyAt:null,exposureSum:0,cashExposureSum:0,turnover:0,skips:0,regimeBars:{bull:0,bear:0,sideways:0,warmup:0}}));
  for(let i=a;i<=b;i++){
    const t=h.BTCUSDT[i][0],at=new Date(t).toISOString(),m=snapshot(h,i,halfSpread);
    const day=features.get(Math.floor(t/DAY)*DAY),regime=marketRegime(day);
    const dailySlot=i<b&&t%DAY===0,sixSlot=i<b&&t%SIX===0;
    const signals=sixSlot&&regime==='sideways'?quantSignals(m,at):undefined;
    for(const account of accounts){
      const {name,p}=account;mark(p,m);if(i===b)continue;
      let d=hold('No decision');let budget=p.cash;
      if(name==='holdUSDT'&&i===a)d=order('SELL','BTCUSDT','Initial conversion');
      else if(name.startsWith('adaptive')&&sixSlot){
        if(regime!=='warmup')account.readyAt??=at;
        const held=heldAssets(p,m,rules,at);
        if(regime==='bear'){
          const largest=[...held].sort((x,y)=>p.positions[y]*m[y].price-p.positions[x]*m[x].price)[0];
          if(largest)d=order('SELL',largest,'Bear: convert to cash');
        }else if(regime==='bull'){
          const alt=held.find(s=>s!=='BTCUSDT');
          if(alt)d=order('SELL',alt,'Bull: rotate altcoin to BTC');
          else if(p.cash>=minOrder)d=order('BUY','BTCUSDT','Bull: allocate cash to BTC');
        }else if(regime==='sideways'&&signals){
          budget=name==='adaptivePct25'?Math.min(p.cash,equity(p,m)*.25):Math.min(p.cash,10);
          d=sidewaysDecision(p,m,rules,at,signals,budget);
        }
      }else if(dailySlot&&name!=='holdBTC'&&name!=='holdUSDT'&&!name.startsWith('adaptive')){
        const target=targetFor(name,day,account.target);
        if(target!==undefined){
          account.readyAt??=at;account.target=target;
          if(target&&p.cash>=minOrder)d=order('BUY','BTCUSDT','Daily regime: BTC');
          else if(!target&&p.positions.BTCUSDT>0)d=order('SELL','BTCUSDT','Daily regime: cash');
        }
      }
      if(d.action!=='HOLD'){
        const fill=execute(p,d,m,rules,at,budget);
        if(fill.outcome==='simulated fill'){account.turnover+=fill.valueUSDT!;mark(p,m);}
        else {account.skips++;if(name==='holdUSDT')throw new Error('Initial USDT sale failed');}
      }
      const value=equity(p,m);account.exposureSum+=p.positions.BTCUSDT*m.BTCUSDT.price/value;account.cashExposureSum+=p.cash/value;account.regimeBars[regime]++;
    }
  }
  const final=snapshot(h,b,halfSpread),lastPrice=final.BTCUSDT.price;
  const results=accounts.map(({name,p,readyAt,exposureSum,cashExposureSum,turnover,skips,regimeBars})=>{
    const value=equity(p,final),sats=value/lastPrice*1e8;
    return {name,finalUSDT:round(value),finalSats:round(sats),returnUSDTpct:round(100*(value/initialUSDT-1)),returnBTCpct:round(100*(sats/(INITIAL_BTC*1e8)-1)),maxDrawdownUSDTpct:round(p.maxDrawdownPct),maxDrawdownBTCpct:round(p.maxDrawdownBtcPct),buys:p.buys,sells:p.sells,feesUSDT:round(p.fees),slippageUSDT:round(p.slippageCost),turnoverUSDT:round(turnover),avgBTCExposurePct:round(100*exposureSum/(b-a)),avgCashExposurePct:round(100*cashExposureSum/(b-a)),readyAt,skips,regimeBars,cashUSDT:round(p.cash),positions:p.positions};
  }).sort((x,y)=>y.finalSats-x.finalSats);
  return {start:new Date(start).toISOString(),endExclusive:new Date(end).toISOString(),bars:b-a,initialUSDT:round(initialUSDT),initialSats:INITIAL_BTC*1e8,startBTCPrice:initialPrice,endBTCPrice:lastPrice,assumptions:{fee:FEE,slippage:SLIPPAGE,halfSpread,minOrder,execution:'next open with synthetic spread',emaSeed:'SMA of first N fully closed UTC days',warmup:'hold initial BTC until required EMA ready',volatility:'population std of last 20 closed daily returns; band=max(1%,vol20)',adaptive:'EMA20/50 gap >1% bull, <-1% bear, otherwise sideways; 6h decisions; one fill per slot; 10 USDT vs 25% equity for sideways entries only; full exits',marks:'15m opens and post-fill; no forced exit'},results};
}
function main(){
  const get=(key:string,def:string)=>process.argv.slice(2).find(x=>x.startsWith(`--${key}=`))?.slice(key.length+3)??def;
  const split=get('split','dev-valid'),out=get('out','backtests/regime-research-v1.json');
  const selected =
    split === 'dev-valid' ? ['development', 'validation'] as const :
    split === 'test' ? ['test'] as const :
    split === 'full' ? ['full'] as const :
    null;
  if(!selected)throw new Error('Use --split=dev-valid, --split=test or --split=full');
  const raw=JSON.parse(readFileSync(get('input','backtests/research-candles.json'),'utf8'));
  if(raw.version!==1)throw new Error('Unsupported history format');const h=raw.candles as History;validateHistory(h);
  const results = Object.fromEntries(
    selected.map(k => {
      const [a, b] = k === 'full'
        ? [periods.development[0], periods.test[1]]
        : periods[k];
      return [k, simulateRegimes(h, Date.parse(a), Date.parse(b), Number(get('half-spread', '0.0001')), Number(get('min-order', '1')))];
    })
  );
  mkdirSync(dirname(out),{recursive:true});writeFileSync(out,JSON.stringify({version:'regime-research-v1',sources:raw.sources,results},null,2)+'\n');
  for(const [name,r] of Object.entries(results)){console.log('\n'+name,r.start,r.endExclusive,'initial USDT',r.initialUSDT);console.table(r.results.map(x=>({strategy:x.name,USDT:x.finalUSDT.toFixed(2),sats:Math.round(x.finalSats),BTCpct:x.returnBTCpct.toFixed(2),USDTpct:x.returnUSDTpct.toFixed(2),DD_BTC:x.maxDrawdownBTCpct.toFixed(2),DD_USDT:x.maxDrawdownUSDTpct.toFixed(2),buys:x.buys,sells:x.sells,fees:x.feesUSDT.toFixed(2),BTCexposure:x.avgBTCExposurePct.toFixed(1),ready:x.readyAt?.slice(0,10)??'—'})));}
  console.log('Saved',out);
}
if(process.argv[1]&&import.meta.url===pathToFileURL(process.argv[1]).href)main();
