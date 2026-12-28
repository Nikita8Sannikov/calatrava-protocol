import test from 'node:test';
import assert from 'node:assert/strict';
import { mkdtemp, readFile, writeFile, rm } from 'node:fs/promises';
import { join } from 'node:path';
import { tmpdir } from 'node:os';
import { CONFIGS, CONFIG_HASH, DAY, BAR, DURATION, advance, validateState, features, mergeDays, parseOHLC, snapshot, run } from '../src/finalists-live.mjs';
const t=Date.UTC(2026,11,28), now=t+7*60_000;
const days=(end=t,ascending=true)=>Array.from({length:320},(_,i)=>({at:end-(319-i)*DAY,close:ascending?10000+i*100:90000-i*100}));
const m=(at=now,price=50000,close=price,overrides={})=>({at,price,close,bid:price*.9999,ask:price*1.0001,closedAt:Math.floor(at/BAR)*BAR,minOrder:1,minQty:1e-8,baseStep:1e-8,quoteStep:1e-6,...overrides});
const first=()=>advance(null,m(),days());
const account=(q,id)=>q.portfolios[id].accounts[0];
const almost=(a,b,e=1e-9)=>assert.ok(Math.abs(a-b)<e,`${a} != ${b}`);

test('exact 14 frozen configs and independent matched starting capital',()=>{
  assert.equal(CONFIGS.length,14);assert.equal(new Set(CONFIGS.map(p=>p.id)).size,14);assert.equal(CONFIG_HASH.length,64);
  const c=id=>CONFIGS.find(p=>p.id===id);
  assert.deepEqual([c('band-optimized').fast,c('band-optimized').band,c('band-optimized').threshold,c('band-optimized').vol_target],[95,.035,.5,.03]);
  assert.deepEqual([c('cross-optimized').fast,c('cross-optimized').slow,c('adaptive-optimized').split,c('adaptive-optimized').slow,c('volatility-optimized').vol_floor],[40,160,.9,290,.02]);
  const q=first();almost(q.initialUSDT,55);almost(q.stats['holdBTC-baseline'].equity,55);assert.equal(q.stats['holdUSDT-baseline'].sells,1);assert.ok(q.stats['holdUSDT-baseline'].equity<55);
  almost(q.portfolios['adaptive-optimized'].accounts.reduce((n,a)=>n+a.btc,0),.0011);
  assert.equal(q.history.length,1);validateState(JSON.parse(JSON.stringify(q)));
});
test('SMA seed, population volatility, immutable daily append',()=>{
  const d=days();const f=features(d);assert.equal(f.close,41900);almost(f.ema[50],39450,1e-7);
  const a=[...d.slice(1),{at:t+DAY,close:42000}];assert.equal(mergeDays(d,a,t+DAY).length,321);
  a[10]={...a[10],close:a[10].close+1};assert.throws(()=>mergeDays(d,a,t+DAY),/changed/);
  assert.throws(()=>features(d.filter((_,i)=>i!==100)),/missing/);
});
test('stop uses latest closed bar, not current price; delayed fill and lock',()=>{
  const q=first();const id='band-stop5';assert.equal(account(q,id).sells,0);
  const a=advance(q,m(now+BAR,44000,49000),null);assert.equal(account(a,id).sells,0);
  const b=advance(a,m(now+2*BAR,48000,47000),null);assert.equal(account(b,id).riskExits,1);assert.equal(account(b,id).locked,true);assert.ok(b.events.some(x=>x.id===id&&x.reason==='stop'&&x.price<48000));
  const c=advance(b,m(now+3*BAR,55000,55000),null);assert.equal(account(c,id).buys,0);
  assert.equal(q.history.length,1);assert.equal(account(q,id).riskExits,0);
});
test('take-profit uses closed bar and failed exit retries, not fabricated fill',()=>{
  const q=first(),id='volatility-optimized';
  const a=advance(q,m(now+BAR,80000,76000,{minOrder:1000}),null);assert.equal(account(a,id).pending,true);assert.equal(account(a,id).riskExits,0);
  const b=advance(a,m(now+2*BAR,79000,78000),null);assert.equal(account(b,id).pending,false);assert.equal(account(b,id).riskExits,1);assert.equal(account(b,id).locked,true);
});
test('skip historical slots, no retroactive trades; expiry and tamper rejected',()=>{
  const q=first(),a=advance(q,m(now+4*BAR,51000,50500),null);assert.equal(a.missedSlots,3);assert.equal(a.history.length,2);assert.throws(()=>advance(a,m(now+4*BAR),null),/Duplicate/);
  assert.throws(()=>advance(a,m(now+DURATION),null),/expired/);
  const bad=structuredClone(a);bad.configs[0].fast=30;assert.throws(()=>validateState(bad),/Invalid/);
  const b=structuredClone(a);b.stats['holdBTC-baseline'].equity+=1;assert.throws(()=>validateState(b),/Invalid/);
});
test('partial allocation respects balance, fees, actual minimum',()=>{
  const d=days();for(let i=d.length-20;i<d.length;i++)d[i].close*=i%2?1.1:.9;
  // force a rising final close for a positive band signal; volatility remains high.
  d.at(-1).close=55000;
  const q=advance(null,m(),d);const id='band-optimized',a=account(q,id);assert.ok(a.btc<.0011);assert.ok(a.cash>0);assert.ok(a.fees>0);assert.ok(q.stats[id].equity<55);assert.ok(a.sells>=1);
  const big=advance(null,m(now,50000,50000,{minOrder:54}),d);assert.equal(account(big,id).sells,0);assert.ok(account(big,id).skips>0);
});
test('Kraken parser excludes unfinished close, rejects missing candles',()=>{
  const row=(a,c)=>[a/1000,'1','2','1',String(c),'0','1',1];
  const data={XBTUSDT:[row(t-2*BAR,49000),row(t-BAR,50000),row(t,99999)],last:0};
  assert.deepEqual(parseOHLC(data,15,now).at(-1),{at:t,close:50000});
  assert.throws(()=>parseOHLC({XBTUSDT:[row(t-2*BAR,49000),row(t,99999)]},15,now),/Noncontiguous/);
  assert.throws(()=>parseOHLC(data,15,now+BAR),/Stale/);
});
test('snapshot uses public ticker after candles, rejects crossed slot',async()=>{
  const row=(a,c)=>[a/1000,'1','2','1',String(c),'0','1',1];
  const get=async(path,params)=>path==='AssetPairs'?{XX:{altname:'XBTUSDT',status:'online',costmin:'1',ordermin:'0.00000001',lot_decimals:8,cost_decimals:6}}:path==='Ticker'?{XX:{c:['50000'],b:['49999'],a:['50001']}}:params.interval==='15'?{XX:[row(t-BAR,49900),row(t,99999)]}:{XX:[...days().map(x=>row(x.at-DAY,x.close)),row(t,99999)]};
  const r=await snapshot(null,{get,clock:()=>now});assert.equal(r.m.price,50000);assert.equal(r.m.close,49900);assert.equal(r.days.at(-1).at,t);
  let i=0;await assert.rejects(snapshot(null,{get,clock:()=>i++?now+BAR:now}),/crossed/);
});
test('atomic file, no duplicate requests, no mutation of original state, corrupt file fails',async()=>{
  const dir=await mkdtemp(join(tmpdir(),'finalists-'));
  try{
    const original='{"legacy":true}';await writeFile(join(dir,'state.json'),original);let calls=0;
    const source=async()=>{calls++;return {m:m(),days:days()};};
    await run(dir,{source,clock:()=>now});const file=join(dir,'finalists.json'),s=await readFile(file,'utf8');
    await run(dir,{source,clock:()=>now});assert.equal(calls,1);assert.equal(await readFile(file,'utf8'),s);assert.equal(await readFile(join(dir,'state.json'),'utf8'),original);
    await run(dir,{source,clock:()=>now+DURATION});assert.equal(calls,1);
    await writeFile(file,'{}');await assert.rejects(run(dir,{source,clock:()=>now+BAR}),/Invalid/);assert.equal(await readFile(file,'utf8'),'{}');
  }finally{await rm(dir,{recursive:true,force:true});}
});

// Reference generated by the unchanged v0.34 Python engine, base cost scenario.
test('parity with Python reference: 14 portfolios, 384 bars, matched prices and costs',()=>{
  const expected={"cross-baseline":[55.0,62.5,0,0,0.0,0],"cross-optimized":[58.215743497934554,0.9460797040440783,0,2,0.05827401751545,1],"band-baseline":[20.559169025345284,81.309807925744,1,1,0.06589433993472002,0],"band-optimized":[59.86789689347182,1.3392233268842535,0,2,0.059927824718190005,1],"volatility-baseline":[20.559169025345284,81.309807925744,1,1,0.06589433993472002,0],"volatility-optimized":[87.85925719560001,7.9999999999999964,0,1,0.0879472044,1],"adaptive-baseline":[37.77958451267264,65.654903962872,1,1,0.03294716996736001,0],"adaptive-optimized":[51.55615792695056,62.5059975626875,1,1,0.006588793609440001,0],"holdBTC-baseline":[55.0,62.5,0,0,0.0,0],"holdUSDT-baseline":[54.91203574725001,0.15993500499998925,0,1,0.05496700275000001,0],"band-stop5":[37.76843940694672,31.330110169187787,1,2,0.13884301258329002,2],"band-vol2-stop5":[54.47154138049206,0.9608338536507999,0,2,0.05452606744794,1],"volatility-stop5":[37.76843940694672,31.330110169187787,1,2,0.13884301258329002,2],"volatility-vol2-stop5":[54.47154138049206,0.9608338536507999,0,2,0.05452606744794,1]};
  const warm=Array.from({length:320},(_,i)=>({at:t-(319-i)*DAY,close:i>=300?Math.trunc((10000+i*100)*(i%2?1.1:.9)):10000+i*100}));
  const segments=[[50000,46000,80000,50000],[50000,40000,30000,30000],[30000,45000,65000,80000],[80000,60000,40000,50000]];
  const opens=segments.flatMap(row=>row.flatMap(v=>Array(24).fill(v)));let q=null;
  for(const [i,price] of opens.entries()){
    const at=t+i*BAR,day=Math.floor(i/96),d=i%96===0?[...warm,...segments.slice(0,day).map((r,j)=>({at:t+(j+1)*DAY,close:r.at(-1)}))]:null;
    q=advance(q,m(at,price,opens[i-1]??price),d);
  }
  for(const p of CONFIGS){const s=q.stats[p.id],actual=[s.equity,s.maxDrawdownPct,s.buys,s.sells,s.fees,s.riskExits];actual.forEach((v,i)=>almost(v,expected[p.id][i],1e-8));}
});
