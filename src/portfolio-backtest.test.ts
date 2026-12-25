import { test } from 'node:test';
import assert from 'node:assert/strict';
import { simulate, snapshot, validateHistory } from './portfolio-backtest.js';
import type { History } from './portfolio-backtest.js';
import { symbols, INITIAL_BTC } from './tournament-core.js';
const BAR=900000, start=Date.parse('2023-01-01T00:00:00Z'), origin=start-31*24*3600000;
function history(mode:'flat'|'up'|'down'='flat'):History{
  const n=33*96+1;
  return Object.fromEntries(symbols.map((s,j)=>[s,Array.from({length:n},(_,i)=>{
    const p=(j===0?50000:100)*(mode==='up'?1+i*.00015:mode==='down'?1-i*.00015:1);
    return [origin+i*BAR,p,p*1.00005,p*.99995,p,100];
  })])) as History;
}
const end=start+2*24*3600000;
const find=(r:ReturnType<typeof simulate>,name:string)=>r.results.find(x=>x.name===name)!;
test('aligned data, snapshot excludes current and future candles from indicators',()=>{
  const h=history();validateHistory(h);const i=31*96;
  const original=snapshot(h,i,.0001);
  h.BTCUSDT[i][4]*=2;h.BTCUSDT[i][2]*=2;h.BTCUSDT[i+1][4]*=3;h.BTCUSDT[i+1][2]*=3;
  assert.deepEqual(snapshot(h,i,.0001),original);
  assert.equal(original.BTCUSDT.candles.at(-1)![0],start-BAR);
  assert.equal(original.BTCUSDT.price,h.BTCUSDT[i][1]);
});
test('reject missing and malformed timestamps',()=>{
  const h=history();h.ETHUSDT[42][0]+=BAR;assert.throws(()=>validateHistory(h),/Invalid or missing/);
});
test('flat market: BTC exact benchmark; cash conversion includes spread, slip and fee; no forced sale',()=>{
  const h=history();const r=simulate(h,start,end);const btc=find(r,'holdBTC'),cash=find(r,'holdUSDT');
  assert.equal(btc.finalSats,INITIAL_BTC*1e8);assert.equal(btc.finalUSDT,55);assert.equal(btc.sells,0);
  assert.equal(cash.sells,1);assert.ok(cash.finalUSDT<55);assert.ok(cash.feesUSDT>0);assert.ok(cash.slippageUSDT>0);
  assert.ok(Math.abs(cash.finalUSDT-INITIAL_BTC*50000*(1-.0001)*(1-.0005)*(1-.001))<1e-7);
  assert.equal(find(r,'momentum1h').sells,0);assert.equal(r.bars,192);
});
test('mark after end-exclusive interval; future candles do not influence past results',()=>{
  const h=history('down');const before=simulate(h,start,end);const i=(end-origin)/BAR;
  h.ETHUSDT[i][4]*=2;h.ETHUSDT[i][2]*=2;assert.deepEqual(simulate(h,start,end),before);
  assert.equal(find(before,'momentum1h').sells,1);assert.ok(find(before,'holdUSDT').returnBTCpct>0);
});
test('regime attribution uses prior 30-day closes and reconciles portfolio return',()=>{
  const r=simulate(history('up'),start,end);const p=find(r,'holdBTC');
  assert.equal(p.regimes.up.bars,r.bars);assert.equal(p.regimes.down.bars,0);assert.equal(p.regimes.sideways.bars,0);
  assert.ok(Math.abs(p.regimes.up.returnUSDTpct-p.returnUSDTpct)<1e-6);
  assert.equal(p.returnBTCpct,0);
});
test('all strategies share initial BTC, decisions never mutate source data and bad dates fail',()=>{
  const h=history(),before=JSON.stringify(h);const r=simulate(h,start,end);
  assert.equal(r.results.length,7);assert.equal(JSON.stringify(h),before);
  assert.throws(()=>simulate(h,start+1,end),/coverage/);
});
