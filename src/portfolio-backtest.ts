import { readFileSync, writeFileSync, mkdirSync } from 'node:fs';
import { dirname } from 'node:path';
import { pathToFileURL } from 'node:url';
import { quantDecision, quantSignals } from './quant.js';
import { symbols, INITIAL_BTC, FEE, SLIPPAGE, STAKE, newPortfolio, execute, equity, mark } from './tournament-core.js';
import type { Markets, Rules, Portfolio, Symbol } from './tournament-core.js';
import type { MultiDecision } from './ai.js';

const BAR=900_000, HOUR=4*BAR, WARMUP=32, REGIME_BARS=30*24*4;
type Candle=number[];
export type History=Record<Symbol,Candle[]>;
const names=['holdBTC','holdUSDT','meanReversion1h','momentum1h','meanReversion6h','momentum6h','momentumRSI6h'] as const;
type Name=typeof names[number];
const regimes=['up','down','sideways'] as const;
type Regime=typeof regimes[number];
const hold=(reason:string):MultiDecision=>({action:'HOLD',symbol:null,reason});
export const periods={development:['2023-01-01','2026-01-01'],validation:['2026-01-01','2026-07-01'],test:['2026-07-01','2026-12-24']} as const;
export function validateHistory(h:History){
  const ref=h.BTCUSDT;
  if(!Array.isArray(ref)||ref.length<WARMUP+2)throw new Error('Not enough BTC candles');
  for(const s of symbols){
    const rows=h[s];if(!Array.isArray(rows)||rows.length!==ref.length)throw new Error(`Different candle count ${s}`);
    for(let i=0;i<rows.length;i++){
      const [t,o,hi,lo,c,v]=rows[i];
      if(rows[i].length!==6||rows[i].some(x=>!Number.isFinite(x))||t%BAR!==0||t!==ref[i][0]||(i>0&&t-rows[i-1][0]!==BAR)||Math.min(o,hi,lo,c)<=0||hi<Math.max(o,c)||lo>Math.min(o,c)||v<0)throw new Error(`Invalid or missing candle ${s} index ${i}`);
    }
  }
}
export function snapshot(h:History,i:number,halfSpread:number):Markets{
  if(i<WARMUP||i>=h.BTCUSDT.length)throw new Error('Snapshot outside history');
  // Only the current OPEN is observable for execution. Indicators see preceding closed candles only.
  return Object.fromEntries(symbols.map(s=>{const price=h[s][i][1];return [s,{price,bid:price*(1-halfSpread),ask:price*(1+halfSpread),candles:h[s].slice(i-WARMUP,i)}];})) as Markets;
}
function regimeAt(h:History,i:number):Regime|undefined{
  if(i<=REGIME_BARS)return undefined;
  const change=h.BTCUSDT[i-1][4]/h.BTCUSDT[i-1-REGIME_BARS][4]-1;
  return change>=.05?'up':change<=-.05?'down':'sideways';
}
function decide(n:Name,p:Portfolio,m:Markets,r:Rules,at:string,t:number,first:boolean,signals:ReturnType<typeof quantSignals>):MultiDecision{
  if(n==='holdBTC')return hold('Passive BTC');
  if(n==='holdUSDT')return first?{action:'SELL',symbol:'BTCUSDT',reason:'Initial conversion'}:hold('Passive USDT');
  const hours=n.endsWith('1h')?1:6;
  if(t%(hours*HOUR)!==0)return hold('Not a decision slot');
  const d=quantDecision(n.startsWith('meanReversion')?'meanReversion':'momentum',p,m,r,at,signals);
  if(n==='momentumRSI6h'&&d.action==='BUY'&&signals[d.symbol as Symbol].rsi>=70)return hold('RSI entry veto');
  return d;
}
const round=(x:number)=>Number(x.toFixed(8));
export function simulate(h:History,start:number,end:number,halfSpread=.0001,minOrder=1){
  if(!Number.isFinite(halfSpread)||halfSpread<0||halfSpread>=.1||!Number.isFinite(minOrder)||minOrder<=0)throw new Error('Invalid execution assumptions');
  const base=h.BTCUSDT[0][0], a=(start-base)/BAR,b=(end-base)/BAR;
  if(!Number.isInteger(a)||!Number.isInteger(b)||a<WARMUP||b<=a||b>=h.BTCUSDT.length)throw new Error('Requested dates outside candle coverage');
  const rules=Object.fromEntries(symbols.map(s=>[s,{basePrecision:'0.00000001',quotePrecision:'0.000001',minOrderAmt:String(minOrder)}])) as Rules;
  const startPrice=h.BTCUSDT[a][1],initialUSDT=INITIAL_BTC*startPrice;
  const accounts=names.map(name=>({name,p:newPortfolio(startPrice),prev:null as null|{equity:number;btc:number;regime:Regime|undefined},regimes:Object.fromEntries(regimes.map(k=>[k,{bars:0,usdtFactor:1,btcFactor:1}])) as Record<Regime,{bars:number;usdtFactor:number;btcFactor:number}>}));
  for(let i=a;i<=b;i++){
    const t=h.BTCUSDT[i][0],at=new Date(t).toISOString(),m=snapshot(h,i,halfSpread),btc=m.BTCUSDT.price;
    const signalSlot=i<b&&t%HOUR===0, signals=signalSlot?quantSignals(m,at):undefined;
    const currentRegime=regimeAt(h,i);
    for(const account of accounts){
      const {name,p}=account,pre=mark(p,m),preBTC=pre/btc;
      const prev=account.prev;
      if(prev?.regime){const q=account.regimes[prev.regime];q.bars++;q.usdtFactor*=pre/prev.equity;q.btcFactor*=preBTC/prev.btc;}
      if(i===b)continue; // End-exclusive trading; final mark at boundary open, no forced exit.
      account.prev={equity:pre,btc:preBTC,regime:currentRegime};
      if((name==='holdUSDT'&&i===a)||(name!=='holdBTC'&&name!=='holdUSDT'&&signals)){
        const d=name==='holdUSDT'?{action:'SELL' as const,symbol:'BTCUSDT',reason:'Initial conversion'}:decide(name,p,m,rules,at,t,i===a,signals!);
        if(d.action!=='HOLD'){
          const fill=execute(p,d,m,rules,at);
          if(name==='holdUSDT'&&fill.outcome!=='simulated fill')throw new Error('Initial USDT benchmark sale failed');
          mark(p,m);
        }
      }
    }
  }
  const final=snapshot(h,b,halfSpread),lastPrice=final.BTCUSDT.price;
  const results=accounts.map(({name,p,regimes:rs})=>{
    const value=equity(p,final),sats=value/lastPrice*1e8;
    return {name,finalUSDT:round(value),finalSats:round(sats),returnUSDTpct:round(100*(value/initialUSDT-1)),returnBTCpct:round(100*(sats/(INITIAL_BTC*1e8)-1)),maxDrawdownUSDTpct:round(p.maxDrawdownPct),maxDrawdownBTCpct:round(p.maxDrawdownBtcPct),buys:p.buys,sells:p.sells,feesUSDT:round(p.fees),slippageUSDT:round(p.slippageCost),cashUSDT:round(p.cash),positions:p.positions,regimes:Object.fromEntries(regimes.map(k=>[k,{bars:rs[k].bars,returnUSDTpct:round((rs[k].usdtFactor-1)*100),returnBTCpct:round((rs[k].btcFactor-1)*100)}]))};
  });
  return {start:new Date(start).toISOString(),endExclusive:new Date(end).toISOString(),bars:b-a,initialUSDT:round(initialUSDT),initialSats:INITIAL_BTC*1e8,startBTCPrice:startPrice,endBTCPrice:lastPrice,assumptions:{fee:FEE,slippage:SLIPPAGE,halfSpread,minOrder,stake:STAKE,basePrecision:1e-8,quotePrecision:1e-6,marks:'15m opens and post-fill, not intrabar',execution:'next candle open with simulated spread, no latency',regime:'prior closed BTC 30-day change >=5% up, <=-5% down, otherwise sideways',finalMark:'no forced liquidation'},results:results.sort((x,y)=>y.finalSats-x.finalSats)};
}
function main(){
  const args=process.argv.slice(2);const get=(key:string,def?:string)=>args.find(x=>x.startsWith(`--${key}=`))?.slice(key.length+3)??def;
  const input=get('input','backtests/research-candles.json')!,out=get('out','backtests/portfolio-research-v1.json')!,split=get('split','dev-valid');
  const selected=split==='dev-valid'?['development','validation'] as const:split==='test'?['test'] as const:null;
  if(!selected)throw new Error('Use --split=dev-valid or --split=test (holdout only after selecting rules)');
  const raw=JSON.parse(readFileSync(input,'utf8'));
  if(raw.version!==1)throw new Error('Unsupported history format');
  const h=raw.candles as History;validateHistory(h);
  const results=Object.fromEntries(selected.map(k=>{const [a,b]=periods[k];return [k,simulate(h,Date.parse(a),Date.parse(b),Number(get('half-spread','0.0001')),Number(get('min-order','1')))];}));
  mkdirSync(dirname(out),{recursive:true});writeFileSync(out,JSON.stringify({version:'portfolio-research-v1',sources:raw.sources,results},null,2)+'\n');
  for(const [name,r] of Object.entries(results)){console.log('\n'+name, r.start,r.endExclusive,'initial USDT',r.initialUSDT);console.table(r.results.map(x=>({strategy:x.name,USDT:x.finalUSDT.toFixed(2),sats:Math.round(x.finalSats),BTCpct:x.returnBTCpct.toFixed(2),USDTpct:x.returnUSDTpct.toFixed(2),DD_BTC:x.maxDrawdownBTCpct.toFixed(2),DD_USDT:x.maxDrawdownUSDTpct.toFixed(2),buys:x.buys,sells:x.sells,fees:x.feesUSDT.toFixed(2)})));}
  console.log('Saved',out);
}
if(process.argv[1]&&import.meta.url===pathToFileURL(process.argv[1]).href)main();
