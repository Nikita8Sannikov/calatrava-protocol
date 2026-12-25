import {test} from 'node:test';
import assert from 'node:assert/strict';
import {advanceHedge,hedgeDue,validateHedge,requestGroq} from './hedge.js';
import type {RequestRole} from './hedge.js';
import {symbols,INITIAL_BTC} from './tournament-core.js';
import type {Markets,Rules} from './tournament-core.js';
import type {NewsContext} from './ai.js';
const at='2026-12-25T09:10:00Z',end=Math.floor(Date.parse(at)/900000)*900000;
const m=Object.fromEntries(symbols.map(s=>{const price=s==='BTCUSDT'?50000:100;return [s,{price,bid:price*.9999,ask:price*1.0001,candles:Array.from({length:32},(_,i)=>[end-(32-i)*900000,price,price,price,price,100])}];})) as Markets;
const r=Object.fromEntries(symbols.map(s=>[s,{basePrecision:'0.000001',quotePrecision:'0.000001',minOrderAmt:'5'}])) as Rules;
const news:NewsContext={fetchedAt:at,status:'ok',items:[]};
const sell={action:'SELL',symbol:'BTCUSDT',reason:'test'},buy={action:'BUY',symbol:'ETHUSDT',reason:'test'};
const analyst={bull:'bull',bear:'bear',uncertainty:'uncertain'};
function mock(approve=true,decision:unknown=sell,control:unknown=sell):RequestRole{return async role=>role==='analyst'?analyst:role==='reviewer'?{approve,reason:'review'}:role==='manager'?decision:control;}
const run=(req=mock())=>advanceHedge(undefined,m,r,news,at,100,req);
test('same market and initial positions; four independent requests, ordered handoff',async()=>{
 const calls:{role:string;data:any}[]=[];const q=await run(async(role,data)=>{calls.push({role,data});return mock()(role,data);});
 assert.deepEqual(calls.map(x=>x.role),['independent','analyst','manager','reviewer']);
 assert.deepEqual(calls[0].data,calls[1].data);assert.deepEqual(calls[2].data.analysis,analyst);assert.deepEqual(calls[3].data.proposal,sell);
 assert.equal(q.history[0].audit.calls,4);assert.equal(q.portfolios.holdBTC.positions.BTCUSDT,INITIAL_BTC);assert.equal(q.portfolios.independent.sells,1);assert.deepEqual(q.portfolios.independent,q.portfolios.hedgeFund);assert.equal(q.initialUSDT,55);validateHedge(q,100);
});
test('reviewer veto blocks only hedge fund',async()=>{const q=await run(mock(false));assert.equal(q.portfolios.independent.sells,1);assert.equal(q.portfolios.hedgeFund.sells,0);assert.match(q.history[0].decisions.hedgeFund.reason,/Вето/);});
test('invalid reviewer response causes paired skip',async()=>{const q=await run(async(role,data)=>role==='reviewer'?{approve:'true',reason:'bad'}:mock()(role,data));assert.equal(q.history[0].audit.errors.length,1);assert.equal(q.portfolios.independent.sells,0);assert.equal(q.portfolios.hedgeFund.sells,0);assert.equal(q.portfolios.holdUSDT.sells,1);});
test('invalid manager symbol fails before reviewer; paired skip',async()=>{const q=await run(mock(true,{action:'SELL',symbol:'DOGEUSDT',reason:'bad'}));assert.equal(q.history[0].audit.calls,3);assert.equal(q.portfolios.independent.sells,0);assert.equal(q.portfolios.hedgeFund.sells,0);});
test('execution screening rejects buys without cash for both arms',async()=>{const q=await run(mock(true,buy,buy));assert.equal(q.history[0].decisions.independent.action,'HOLD');assert.equal(q.history[0].decisions.hedgeFund.action,'HOLD');assert.equal(q.portfolios.independent.cash,0);});
test('provider failure skips pair and stops extra calls',async()=>{const q=await run(async()=>{throw new Error('Groq HTTP 429');});assert.equal(q.history[0].audit.calls,1);assert.equal(q.portfolios.independent.sells,0);assert.equal(q.portfolios.hedgeFund.sells,0);});
test('main AI failure consumes zero extra calls',async()=>{const q=await advanceHedge(undefined,m,r,news,at,100,async()=>{throw new Error('unexpected call');},true);assert.equal(q.history[0].audit.calls,0);assert.equal(q.history[0].audit.errors.length,1);});
test('no duplicate/early steps; resume without mutating old state',async()=>{const q=await run(),before=JSON.stringify(q);assert.equal(hedgeDue(q,102),false);assert.equal(hedgeDue(q,103),true);await assert.rejects(()=>advanceHedge(q,m,r,news,at,100,mock()),/Duplicate/);const later=await advanceHedge(q,m,r,news,at,103,mock(true,buy,buy));assert.equal(JSON.stringify(q),before);assert.equal(later.history.length,2);assert.equal(later.portfolios.independent.buys,1);assert.equal(later.portfolios.hedgeFund.buys,1);validateHedge(later,104);});
test('Groq role request does not retry HTTP 429',async()=>{const old=globalThis.fetch,key=process.env.GROQ_API_KEY;let count=0;process.env.GROQ_API_KEY='dummy';globalThis.fetch=async()=>{count++;return new Response('',{status:429});};try{await assert.rejects(()=>requestGroq('analyst',{}),/429/);assert.equal(count,1);}finally{globalThis.fetch=old;if(key===undefined)delete process.env.GROQ_API_KEY;else process.env.GROQ_API_KEY=key;}});
