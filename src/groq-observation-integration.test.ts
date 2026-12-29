import {test} from 'node:test';
import assert from 'node:assert/strict';
import {decideMulti} from './ai.js';
import type {Market} from './bybit.js';
import type {TradeMemory} from './trade-memory.js';
import {COMPACT_INPUT} from './ai-compact.js';
import {COMPACT_INPUT_V2} from './groq-observation.js';
const market:Market={price:50000,bid:49999,ask:50001,candles:Array.from({length:32},(_,i)=>[i*900000,50000+i,50005+i,49995+i,50000+i,1.123456789])};
const markets={BTCUSDT:market};
const portfolio={cash:0,positions:{BTCUSDT:{quantity:.0011,valueUSDT:55}}};
const tournament={initialBTC:.0011,initialUSDT:55,equityBTC:.0011};
const memory:TradeMemory={recent:[{at:'2026-12-29T00:00:00Z',action:'HOLD',symbol:null,outcome:'HOLD',reason:'old explanation'}]};
test('Groq cloud v2 uses packed input; v1 still available and non-cloud use rejected',async t=>{
 const key=process.env.GROQ_API_KEY;process.env.GROQ_API_KEY='mock-key';t.after(()=>{if(key===undefined)delete process.env.GROQ_API_KEY;else process.env.GROQ_API_KEY=key;});
 const requests:any[]=[];
 t.mock.method(globalThis,'fetch',async (_input:string|URL|Request,init?:RequestInit)=>{
  requests.push(JSON.parse(String(init?.body)));return new Response(JSON.stringify({choices:[{message:{content:'{"action":"HOLD","symbol":null,"reason":"test"}'}}],usage:{prompt_tokens:100,completion_tokens:20,total_tokens:120}}));
 });
 for(const mode of [COMPACT_INPUT,COMPACT_INPUT_V2])assert.equal((await decideMulti(markets,portfolio,'groq','demo',mode,memory,undefined,undefined,tournament)).action,'HOLD');
 const [old,newer]=requests.map(r=>JSON.parse(r.messages[1].content));
 assert.equal(old.markets.BTCUSDT.recent15m.length,8);assert.equal(newer.markets.BTCUSDT.recent15m.length,4);
 assert.deepEqual(newer.markets.BTCUSDT.indicators,old.markets.BTCUSDT.indicators);assert.deepEqual(newer.portfolio,portfolio);
 assert.equal(newer.tradeMemory.rows.length,1);assert.equal(newer.tradeMemory.rows[0][0],memory.recent[0].at);
 assert.match(requests[1].messages[0].content,/Observation v2/);
 assert.equal(requests[0].model,requests[1].model);assert.equal(requests[0].max_completion_tokens,requests[1].max_completion_tokens);
 await assert.rejects(decideMulti(markets,portfolio,'groq','historical',COMPACT_INPUT_V2),/restricted/);
 assert.equal(requests.length,2);
});
