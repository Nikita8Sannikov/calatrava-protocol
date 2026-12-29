import {test} from 'node:test';
import assert from 'node:assert/strict';
import {packObservation, ANALYST_SCHEMA, WIRE_GUIDE} from './groq-observation.js';
const rows=Array.from({length:8},(_,i)=>[100+i,103+i,98+i,102+i,1.234567891+i]);
const entries=Array.from({length:8},(_,i)=>({at:new Date(i*3600000).toISOString(),action:i%3?'HOLD':'BUY',symbol:i%3?null:'BTCUSDT',outcome:i%3?'HOLD':'simulated fill',reason:'Длинное объяснение предыдущего решения. '.repeat(4),cashAfter:12.12345678901234,...(i%3?{}:{quantity:.0002,executionPrice:50000,valueUSDT:10,priceChangeSinceBuyPct:.12345})}));
const portfolio={cash:12.12345678901234,positions:{BTCUSDT:{quantity:.0011,valueUSDT:55.123456789}}};
const input={portfolio,permitted:[{action:'HOLD',symbol:null}],tradeMemory:{recent:entries},markets:Object.fromEntries(['BTCUSDT','ETHUSDT','SOLUSDT'].map(s=>[s,{price:109,olderBlocks:[[8,90,110,89,100,10.123456789]],recent15m:rows,indicators:{rsi14:54.12345678}}])),news:{status:'ok',items:Array.from({length:3},()=>({title:'Title',content:'Market evidence. '.repeat(30),published_date:'date'}))}};
test('main: preserves authority, indicators and last four closes; earlier four aggregate',()=>{
 const before=structuredClone(input),p=packObservation(input) as any;
 assert.deepEqual(input,before); assert.deepEqual(p.portfolio,portfolio); assert.deepEqual(p.permitted,input.permitted);
 const m=p.markets.BTCUSDT; assert.equal(m.price,109);assert.deepEqual(m.indicators,input.markets.BTCUSDT.indicators);
 assert.deepEqual(m.recent15m.map((c:number[])=>c.slice(0,4)),rows.slice(4).map(c=>c.slice(0,4)));
 assert.deepEqual(m.olderBlocks[1].slice(0,5),[4,100,106,98,105]);
 assert.equal(m.olderBlocks[1][5],Number(rows.slice(0,4).reduce((n,c)=>n+c[4],0).toPrecision(5)));
});
test('both memory shapes; same executions, all rows, prior HOLD reasons omitted',()=>{
 for(const memory of [entries,{recent:entries}]){
  const p=packObservation({tradeMemory:memory}) as any; const t=p.tradeMemory; assert.equal(t.rows.length,8);
  const decoded=t.rows.map((r:unknown[])=>Object.fromEntries(t.fields.map((k:string,i:number)=>[k,r[i]])));
  decoded.forEach((d:any,i:number)=>{assert.equal(d.at,entries[i].at);assert.equal(d.action,entries[i].action);assert.equal(d.outcome,entries[i].outcome);assert.equal(d.quantity,entries[i].quantity??null);assert.equal(d.reason,entries[i].action==='HOLD'?null:entries[i].reason.slice(0,60));});
 }
});
test('role market data, facts and handoff remain intact',()=>{
 const role={...input,markets:{BTCUSDT:{price:50000,bid:49999,ask:50001,recentCloses:[1,2,3],indicators:{rsi14:51}}},analysis:{bull:'b',bear:'s',uncertainty:'u'},proposal:{action:'HOLD',symbol:null},facts:{key:'fact'},standings:[{equity:55}]};
 const p=packObservation(role) as any; for(const k of ['markets','analysis','proposal','facts','standings','portfolio','permitted'] as const)assert.deepEqual(p[k],role[k]);
 assert.equal(p.news.items[0].content.length,160); assert.equal(p.news.items[0].published_date,'date');
});
test('fixture wire size smaller, guide included; bytes are not tokens',()=>{
 const before=Buffer.byteLength(JSON.stringify(input)); const after=Buffer.byteLength(JSON.stringify(packObservation(input)))+Buffer.byteLength(WIRE_GUIDE);
 console.log(`main synthetic payload + guide: ${before} -> ${after} bytes`); assert.ok(after<before*.85);
});
test('analyst schema keeps required strings; local nonempty check remains necessary',()=>{
 const s=ANALYST_SCHEMA.json_schema;assert.equal(s.strict,true);assert.equal(s.schema.additionalProperties,false);assert.deepEqual(s.schema.required,['bull','bear','uncertainty']);
});
