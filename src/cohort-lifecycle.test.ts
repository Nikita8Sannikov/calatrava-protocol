import { test } from 'node:test';
import assert from 'node:assert/strict';
import { DAY_MS, planCohorts, needsAI, hasWork, recordLifecycle, validateLifecycle, durationsFor } from './cohort-lifecycle.js';
import type { LifecycleInput } from './cohort-lifecycle.js';
const start=Date.UTC(2026,11,25), d=30*DAY_MS;
const clock=(days:number)=>({startedAt:new Date(start+days*DAY_MS).toISOString(),lastSlot:1});
const state:LifecycleInput={startedAt:start,lastSlot:1,settings:{durationMs:d},quant:clock(1),hedge:clock(2),competitive:clock(3),hybrid:clock(4),regime:clock(5)};
const due={hedge:()=>true,competitive:(blocked:boolean)=>!blocked,hybrid:(blocked:boolean)=>!blocked};
const plan=(days:number,s:LifecycleInput|null=state,cloud=true)=>planCohorts(s,start+days*DAY_MS,100,cloud,due);
test('new tournament starts main, quant, hedge and regime; retains cohort priorities',()=>{
  assert.deepEqual(plan(0,null),{main:true,quant:true,hedge:true,competitive:false,hybrid:false,regime:true,adaptive:true});
});
test('at main deadline, independent cohorts stay active and main stops',()=>{
  assert.deepEqual(plan(30),{main:false,quant:true,hedge:true,competitive:false,hybrid:false,regime:true,adaptive:false});
});
test('expired higher priority cohort does not block next group',()=>{
  assert.deepEqual(plan(32),{main:false,quant:false,hedge:false,competitive:true,hybrid:false,regime:true,adaptive:false});
  assert.deepEqual(plan(33),{main:false,quant:false,hedge:false,competitive:false,hybrid:true,regime:true,adaptive:false});
});
test('EMA runs for 365 days from its own start and needs no Groq/news',()=>{
  assert.equal(durationsFor(d).regime,365*DAY_MS);
  const p=plan(34);assert.deepEqual(p,{main:false,quant:false,hedge:false,competitive:false,hybrid:false,regime:true,adaptive:false});assert.equal(needsAI(p),false);assert.equal(hasWork(p),true);
  assert.equal(plan(369.999).regime,true);assert.equal(hasWork(plan(370)),false);
});
test('uninitialized cohorts cannot start after main expiry and cloud groups stay cloud-only',()=>{
  const s={startedAt:start,lastSlot:1,settings:{durationMs:d}};
  assert.equal(hasWork(plan(30,s)),false);
  assert.deepEqual(plan(0,s,false),{main:true,quant:true,hedge:false,competitive:false,hybrid:false,regime:false,adaptive:false});
});
test('not-yet-due AI cohorts do not trigger calls or block EMA',()=>{
  const p=planCohorts(state,start+30*DAY_MS,100,true,{hedge:()=>false,competitive:()=>false,hybrid:()=>false});
  assert.equal(needsAI(p),false);assert.equal(p.regime,true);
});
test('legacy state remains valid; global scheduler may advance beyond frozen main history',()=>{
  const main={slot:1,at:new Date(start).toISOString()};validateLifecycle(undefined,1,main,d);
  assert.throws(()=>validateLifecycle(undefined,2,main,d),/legacy/);
  const l=recordLifecycle(undefined,d,2,new Date(start+DAY_MS).toISOString(),['error']);
  validateLifecycle(l,2,main,d);assert.equal(l.recentErrors.length,1);
  assert.throws(()=>validateLifecycle(l,3,main,d),/lifecycle/);
  assert.throws(()=>recordLifecycle(l,d,2,l.lastAt,[]),/Duplicate/);
  assert.throws(()=>validateLifecycle({...l,durationsMs:{...l.durationsMs,regime:d}},2,main,d),/lifecycle/);
});
test('scheduler error history is bounded and recording does not mutate previous state',()=>{
  let l=recordLifecycle(undefined,d,1,new Date(start).toISOString(),['first']);const original=structuredClone(l);
  const previous=l;for(let i=2;i<=105;i++)l=recordLifecycle(l,d,i,new Date(start+i*1000).toISOString(),['error']);
  assert.deepEqual(previous,original);assert.equal(l.recentErrors.length,100);assert.equal(l.recentErrors[0].slot,6);
});

test('adaptive gets its own 365-day clock and needs no AI; legacy lifecycle remains valid',()=>{
  const s={...state,adaptive:clock(6)};
  assert.equal(plan(370,s).regime,false);assert.equal(plan(370,s).adaptive,true);assert.equal(needsAI(plan(370,s)),false);assert.equal(hasWork(plan(371,s)),false);
  const l=recordLifecycle(undefined,d,2,new Date(start+DAY_MS).toISOString(),[]);delete l.durationsMs.adaptive;validateLifecycle(l,2,{slot:1,at:new Date(start).toISOString()},d);
});
