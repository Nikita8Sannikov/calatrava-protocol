import {test} from 'node:test';
import assert from 'node:assert/strict';
import {advanceHybrid,hybridDue,validateHybrid,previewTrade,parseHybridVerdict,hybridResponseFormat,parseHybridResponse} from './hybrid.js';
import {newPortfolio,symbols,INITIAL_BTC,execute} from './tournament-core.js';
import type {Markets,Rules} from './tournament-core.js';
import type {NewsContext} from './ai.js';
const at='2026-12-25T09:17:00Z', end=Math.floor(Date.parse(at)/900000)*900000;
function markets(mode:'up'|'down'|'flat'):Markets{return Object.fromEntries(symbols.map(s=>{const c=Array.from({length:32},(_,i)=>{const p=(s==='BTCUSDT'?50000:100)*(mode==='up'?1+i*.005:mode==='down'?1-i*.015:1);return [end-(32-i)*900000,p,p*1.001,p*.999,p,100];});const price=c.at(-1)![4];return [s,{price,bid:price*.9999,ask:price*1.0001,candles:c}];})) as Markets;}
const rules=Object.fromEntries(symbols.map(s=>[s,{basePrecision:'0.00000001',quotePrecision:'0.000001',minOrderAmt:'1'}])) as Rules;
const news:NewsContext={fetchedAt:at,status:'ok',items:[]};
const never=async()=>{throw new Error('unexpected LLM call');};
const approve=async()=>({approve:true,reasonCode:'supported',evidence:['candidate.cash','candidate.signal']});
const veto=async()=>({approve:false,reasonCode:'uncertain',evidence:['candidate.signal']});
const first=()=>advanceHybrid(undefined,markets('down'),rules,news,at,100,never);
test('preview SELL releases cash and makes subsequent buys possible without mutating portfolio',()=>{const m=markets('flat'),p=newPortfolio(50000),d={action:'SELL',symbol:'BTCUSDT',reason:'test'} as const,before=structuredClone(p),v=previewTrade(p,d,m,rules,at);assert.deepEqual(p,before);assert.equal(v.before.cash,0);assert.deepEqual(v.before.affordableBuySymbols,[]);assert.ok(v.after.cash>54);assert.deepEqual(v.after.affordableBuySymbols,[...symbols]);assert.equal(v.after.positions.BTCUSDT.quantity,0);assert.ok(v.feeUSDT>0&&v.slippageUSDT>0);const fill=execute(p,d,m,rules,at);assert.equal(v.after.cash,p.cash);assert.equal(v.quantity,fill.quantity);});
test('no signal means no API call, all start with same BTC',async()=>{const q=await advanceHybrid(undefined,markets('flat'),rules,news,at,100,never);assert.equal(q.history[0].audit.calls,0);assert.equal(q.history[0].audit.mode,'no-signal');assert.equal(q.portfolios.hybrid.positions.BTCUSDT,INITIAL_BTC);assert.equal(q.portfolios.momentum.positions.BTCUSDT,INITIAL_BTC);assert.equal(q.portfolios.holdUSDT.sells,1);validateHybrid(q,100);});
test('momentum exits automatically without model, even if main API failed',async()=>{const q=await advanceHybrid(undefined,markets('down'),rules,news,at,100,never,true);assert.equal(q.history[0].audit.calls,0);assert.equal(q.history[0].audit.mode,'automatic-exit');assert.equal(q.portfolios.hybrid.sells,1);assert.deepEqual(q.portfolios.hybrid,q.portfolios.momentum);assert.ok(q.history[0].audit.previews.hybrid!.after.cash>0);});
test('approved entry is exactly precomputed, same as control; old state unchanged',async()=>{const q=await first(),old=JSON.stringify(q);let seen:any;const next=await advanceHybrid(q,markets('up'),rules,news,at,106,async data=>{seen=data;return approve();});const h=next.history.at(-1)!;assert.equal(h.audit.calls,1);assert.equal(h.audit.verdict?.approve,true);assert.equal(h.decisions.hybrid.action,'BUY');assert.deepEqual(h.decisions.hybrid,h.audit.candidate);assert.deepEqual(next.portfolios.hybrid,next.portfolios.momentum);assert.equal(seen.preview.after.cash,next.portfolios.hybrid.cash);assert.equal(JSON.stringify(q),old);validateHybrid(next,106);});
test('veto affects only hybrid, not pure momentum',async()=>{const next=await advanceHybrid(await first(),markets('up'),rules,news,at,106,veto);assert.equal(next.portfolios.hybrid.buys,0);assert.equal(next.portfolios.momentum.buys,1);assert.match(next.history.at(-1)!.decisions.hybrid.reason,/Вето/);});
test('API failure skips paired entries; errors preserved',async()=>{const next=await advanceHybrid(await first(),markets('up'),rules,news,at,106,async()=>{throw new Error('429');});assert.equal(next.history.at(-1)!.audit.mode,'paired-skip');assert.deepEqual(next.history.at(-1)!.audit.errors,['429']);assert.equal(next.portfolios.hybrid.buys,0);assert.equal(next.portfolios.momentum.buys,0);});
test('main failure blocks new LLM requests and entries',async()=>{const next=await advanceHybrid(await first(),markets('up'),rules,news,at,106,never,true);assert.equal(next.history.at(-1)!.audit.calls,0);assert.equal(next.portfolios.hybrid.buys,0);assert.equal(next.portfolios.momentum.buys,0);});
test('strict verdict rejects nonexistent facts and contradictory reason codes',()=>{assert.throws(()=>parseHybridVerdict({approve:true,reasonCode:'risk',evidence:['a']},{a:'a'}),/verdict/);assert.throws(()=>parseHybridVerdict({approve:true,reasonCode:'supported',evidence:['fake']},{a:'a'}),/evidence/);assert.deepEqual(parseHybridVerdict({approve:true,reasonCode:'supported',evidence:['a'],action:'SELL'},{a:'a'}),{approve:true,reasonCode:'supported',evidence:['a']});});
test('resume preserves interval, earlier cohorts have priority',async()=>{const q=await first();assert.equal(hybridDue(q,105),false);assert.equal(hybridDue(q,106,true),false);assert.equal(hybridDue(q,106),true);await assert.rejects(()=>advanceHybrid(q,markets('flat'),rules,news,at,105,never),/Duplicate/);assert.throws(()=>validateHybrid(q,99),/Invalid/);});

test('strict Groq schema constrains reason and exact evidence to current facts',()=>{
 const f={'BTCUSDT.rsi':'RSI14=100','candidate.cash':'cash after trade'};
 const format=hybridResponseFormat(f),schema=format.json_schema.schema;
 assert.equal(format.type,'json_schema');assert.equal(format.json_schema.strict,true);
 assert.deepEqual(schema.properties.evidence.enum,Object.keys(f));
 assert.deepEqual(schema.properties.reasonCode.enum,['supported','conflicting','uncertain','costs','risk']);
 assert.deepEqual(schema.required,['reasonCode','evidence']);assert.equal(schema.additionalProperties,false);
 assert.throws(()=>hybridResponseFormat({}),/No facts/);
});
test('wire verdict derives approval and preserves internal audit shape',()=>{
 const f={a:'fact'};
 assert.deepEqual(parseHybridResponse({reasonCode:'supported',evidence:'a'},f),{approve:true,reasonCode:'supported',evidence:['a']});
 assert.deepEqual(parseHybridResponse({reasonCode:'risk',evidence:'a'},f),{approve:false,reasonCode:'risk',evidence:['a']});
 assert.throws(()=>parseHybridResponse({reasonCode:'supported',evidence:'made up'},f),/evidence/);
 assert.throws(()=>parseHybridResponse({reasonCode:'unknown',evidence:'a'},f),/verdict/);
 assert.throws(()=>parseHybridResponse({reasonCode:'risk',evidence:'a',approve:true},f),/fields/);
 assert.throws(()=>parseHybridResponse({reasonCode:'supported',evidence:['a']},f),/fields/);
});
test('strict wire verdict integrates with entry review and veto leaves control intact',async()=>{
 const q=await first();const next=await advanceHybrid(q,markets('up'),rules,news,at,106,async data=>{
   const facts=(data as {facts:Record<string,string>}).facts;
   return parseHybridResponse({reasonCode:'risk',evidence:'candidate.exposure'},facts);
 });
 const h=next.history.at(-1)!;assert.deepEqual(h.audit.errors,[]);assert.equal(h.audit.calls,1);
 assert.equal(h.audit.verdict?.approve,false);assert.equal(h.decisions.hybrid.action,'HOLD');assert.equal(h.decisions.momentum.action,'BUY');
});
