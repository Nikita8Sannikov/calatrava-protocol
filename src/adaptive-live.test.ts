import { test } from 'node:test';
import assert from 'node:assert/strict';
import { advanceAdaptive, validateAdaptive, adaptiveNames } from './adaptive-live.js';
import { advanceRegime } from './regime-live.js';
import { DAY } from './regime-daily.js';
import { INITIAL_BTC, symbols } from './tournament-core.js';
import type { Markets, Rules } from './tournament-core.js';
const start=Date.UTC(2026,11,28), hour=3600000, at=(t:number)=>new Date(t).toISOString(), slot=(t:number)=>t/hour;
const rows=(direction=-1)=>Array.from({length:240},(_,i)=>({at:start-(239-i)*DAY,close:50000+direction*i*100}));
const m=(price=30000):Markets=>{const market=()=>({price,bid:price*.9999,ask:price*1.0001,candles:[] as number[][]});return {BTCUSDT:market(),ETHUSDT:market(),SOLUSDT:market()};};
const r=(min='1')=>Object.fromEntries(symbols.map(k=>[k,{basePrecision:'0.00000001',quotePrecision:'0.000001',minOrderAmt:min}])) as Rules;
const source=async()=>rows();
const near=(a:number,b:number)=>assert.ok(Math.abs(a-b)<1e-7,`${a} != ${b}`);
test('two half-sized sleeves share exactly 0.0011 BTC; matched controls start at same snapshot',async()=>{
 const q=await advanceAdaptive(undefined,m(),r(),at(start),slot(start),async()=>rows(1));
 assert.equal(q.accounts.sleeveSlow.positions.BTCUSDT,INITIAL_BTC/2);assert.equal(q.accounts.sleeveFast.positions.BTCUSDT,INITIAL_BTC/2);
 near(q.stats.adaptiveTwoSleeves.equity,q.initialUSDT);assert.equal(q.stats.adaptiveTwoSleeves.buys,0);
 for(const k of ['holdBTC','crossEMA50_200','priceEMA50Band'] as const)near(q.stats[k].equity,q.initialUSDT);
 assert.equal(q.stats.holdUSDT.sells,1);validateAdaptive(q,q.lastSlot);
});
test('bearish initial signal sells both sleeves; costs and aggregate drawdown use total equity',async()=>{
 const q=await advanceAdaptive(undefined,m(),r(),at(start),slot(start),source), a=q.stats.adaptiveTwoSleeves;
 assert.equal(a.sells,2);assert.equal(a.btc,0);near(a.cash,q.accounts.sleeveSlow.cash+q.accounts.sleeveFast.cash);
 near(a.fees,q.accounts.sleeveSlow.fees+q.accounts.sleeveFast.fees);near(a.maxDrawdownPct,100*(1-a.equity/q.initialUSDT));
 const q2=await advanceAdaptive(q,m(40000),r(),at(start+hour),slot(start+hour),async()=>{throw Error('unexpected fetch');});
 assert.equal(q2.daily.length,1);near(q2.stats.adaptiveTwoSleeves.equity,a.equity);assert.equal(q.history.length,1);assert.equal(q2.history.length,2);validateAdaptive(q2,q2.lastSlot);
});
test('minimum applies per sleeve; no cash transfer or artificial consolidated sale',async()=>{
 const q=await advanceAdaptive(undefined,m(10000),r('8'),at(start),slot(start),source);
 assert.equal(q.stats.adaptiveTwoSleeves.sells,0);assert.equal(q.stats.crossEMA50_200.sells,1);assert.equal(q.stats.holdUSDT.sells,1);
 assert.equal(q.daily[0].outcomes.sleeveSlow.outcome.startsWith('skipped'),true);near(q.stats.adaptiveTwoSleeves.btc,INITIAL_BTC);
});
test('disagreement buys one sleeve only; existing accounts do not reset',async()=>{
 const q=await advanceAdaptive(undefined,m(),r(),at(start),slot(start),source);
 const next={at:start+DAY,close:60000};
 const q2=await advanceAdaptive(q,m(),r(),at(next.at),slot(next.at),async()=>[...rows().slice(1),next]);
 assert.equal(q2.targets.sleeveSlow,false);assert.equal(q2.targets.sleeveFast,true);assert.equal(q2.accounts.sleeveSlow.buys,0);assert.equal(q2.accounts.sleeveFast.buys,1);
 near(q2.accounts.sleeveSlow.cash,q.accounts.sleeveSlow.cash);assert.equal(q2.startedAt,q.startedAt);assert.equal(q2.stats.holdUSDT.sells,1);validateAdaptive(q2,q2.lastSlot);
});
test('matched full-size controls reproduce original regime engine across dates',async()=>{
 const a=await advanceAdaptive(undefined,m(),r(),at(start),slot(start),source), b=await advanceRegime(undefined,m(),r(),at(start),slot(start),source);
 for(const k of adaptiveNames.filter(k=>k!=='adaptiveTwoSleeves')){const key=k as Exclude<typeof k,'adaptiveTwoSleeves'>;near(a.stats[key].equity,b.history[0].stats[key].equity);near(a.stats[key].fees,b.history[0].stats[key].fees);}
 const next={at:start+DAY,close:60000};const src=async()=>[...rows().slice(1),next];
 const a2=await advanceAdaptive(a,m(35000),r(),at(next.at),slot(next.at),src),b2=await advanceRegime(b,m(35000),r(),at(next.at),slot(next.at),src);
 for(const k of ['crossEMA50_200','priceEMA50Band','holdBTC','holdUSDT'] as const){near(a2.stats[k].equity,b2.history.at(-1)!.stats[k].equity);near(a2.stats[k].fees,b2.history.at(-1)!.stats[k].fees);}
});
test('duplicate slots, stale history and invalid benchmark fail closed; previous state unchanged',async()=>{
 const q=await advanceAdaptive(undefined,m(),r(),at(start),slot(start),source),before=JSON.stringify(q);
 await assert.rejects(advanceAdaptive(q,m(),r(),at(start),slot(start),source),/Duplicate/);
 await assert.rejects(advanceAdaptive(q,m(),r(),at(start+DAY),slot(start+DAY),source),/Missing/);
 await assert.rejects(advanceAdaptive(undefined,m(1000),r('5'),at(start),slot(start),source),/benchmark/);
 assert.equal(JSON.stringify(q),before);assert.throws(()=>validateAdaptive({...q,lastSlot:q.lastSlot+1},q.lastSlot),/Invalid/);
});
