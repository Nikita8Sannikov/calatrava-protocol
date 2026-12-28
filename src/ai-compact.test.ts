import { test } from 'node:test';
import assert from 'node:assert/strict';
import { COMPACT_INPUT, compactMarkets, compactMemory, compactNews } from './ai-compact.js';
import { decideMulti } from './ai.js';
import type { AIUsage, NewsContext } from './ai.js';
import type { Market } from './bybit.js';
import type { TradeMemory } from './trade-memory.js';
import { indicators } from './indicators.js';

const candles = (price: number) => Array.from({length:32}, (_,i) => {
  const o = price * (1 + Math.sin(i/6)*.02), c = o * (1 + Math.cos(i)*.003);
  return [i*900_000, ...[o, Math.max(o,c)*1.001, Math.min(o,c)*.999, c].map(v=>Number(v.toFixed(price>=10000?1:2))), Number((12.123456789+i*.42).toFixed(8))];
});
const markets: Record<string,Market> = Object.fromEntries(([['BTCUSDT',50000],['ETHUSDT',2000],['SOLUSDT',100]] as const).map(([s,p])=>[s,{price:p,bid:Number(p)*.9999,ask:Number(p)*1.0001,candles:candles(Number(p))}]));
const portfolio = {cash:12.345678,positions:{BTCUSDT:{quantity:.0011,valueUSDT:55},ETHUSDT:{quantity:0,valueUSDT:0},SOLUSDT:{quantity:0,valueUSDT:0}}};
const tournament = {initialBTC:.0011,initialUSDT:55,equityBTC:.0011};
const memory: TradeMemory = {recent: Array.from({length:8},(_,i)=>({at:new Date(i*3600000).toISOString(),action:'BUY',symbol:'BTCUSDT',outcome:'simulated fill',reason:'previous reasoning '.repeat(20),quantity:.0001,executionPrice:50000,valueUSDT:5,cashAfter:12,priceChangeSinceBuyPct:.25}))};
const news: NewsContext = {status:'ok',fetchedAt:'2026-12-28T00:00:00Z',items:Array.from({length:3},(_,i)=>({title:`News ${i}`,url:`https://example.com/article/${i}`,content:'Market context and reported facts. '.repeat(25),published_date:'2026-12-27T23:00:00Z',score:.8}))};
const rounded = (v:number)=>Number(v.toPrecision(8));

test('compact input keeps full-history indicators, latest 8 candles and older OHLCV aggregates',()=>{
  const before=structuredClone(markets), compact=compactMarkets(markets);
  for(const [s,m] of Object.entries(markets)){
    const c=compact[s]; assert.deepEqual(c.indicators,indicators(m.candles));
    assert.equal(c.price,m.price); assert.equal(c.olderBlocks.length,3);
    for(let i=0;i<3;i++){
      const rows=m.candles.slice(i*8,i*8+8);
      assert.deepEqual(c.olderBlocks[i],[8,...[rows[0][1],Math.max(...rows.map(r=>r[2])),Math.min(...rows.map(r=>r[3])),rows[7][4],rows.reduce((n,r)=>n+r[5],0)].map(rounded)]);
    }
    assert.deepEqual(c.recent15m,m.candles.slice(-8).map(r=>r.slice(1,6).map(rounded)));
  }
  assert.deepEqual(markets,before);
});
test('memory preserves all executions and numeric fields; news retains dates and status without URLs',()=>{
  const m=compactMemory(memory),n=compactNews(news);
  assert.equal(m.recent.length,8); assert.equal(n.items.length,3);
  for(let i=0;i<8;i++)assert.deepEqual(m.recent[i],{...memory.recent[i],reason:memory.recent[i].reason!.slice(0,100)});
  for(let i=0;i<3;i++){const {url,content,...rest}=news.items[i];assert.deepEqual(n.items[i],{...rest,content:content.slice(0,300)});}
  assert.equal(n.fetchedAt,news.fetchedAt);assert.equal(n.status,news.status);
  assert.ok(memory.recent[0].reason!.length>100);assert.ok(news.items[0].content.length>300);
});
test('Groq compact requests are smaller, preserve portfolio and return usage; old mode remains full',async t=>{
  const previous=process.env.GROQ_API_KEY;process.env.GROQ_API_KEY='mock-key';t.after(()=>{if(previous===undefined)delete process.env.GROQ_API_KEY;else process.env.GROQ_API_KEY=previous;});
  const requests:string[]=[];const usage:AIUsage[]=[];
  t.mock.method(globalThis,'fetch',async (_input: string | URL | Request, init?:RequestInit)=>{
    requests.push(String(init?.body));return new Response(JSON.stringify({choices:[{message:{content:'{"action":"HOLD","symbol":null,"reason":"test"}'}}],usage:{prompt_tokens:1000,completion_tokens:100,total_tokens:1100}}));
  });
  const call=(mode:'indicators-v1'|typeof COMPACT_INPUT,withNews:boolean)=>decideMulti(markets,portfolio,'groq','demo',mode,memory,undefined,withNews?news:undefined,tournament,u=>usage.push(u));
  for(const withNews of [false,true]){
    assert.equal((await call('indicators-v1',withNews)).action,'HOLD');assert.equal((await call(COMPACT_INPUT,withNews)).action,'HOLD');
    const raw=requests.at(-2)!,small=requests.at(-1)!;
    assert.ok(Buffer.byteLength(small)<Buffer.byteLength(raw)*.8, 'fixture must reduce request bytes by at least 20%');
    const a=JSON.parse(raw),b=JSON.parse(small),p=JSON.parse(a.messages[1].content),q=JSON.parse(b.messages[1].content);
    assert.deepEqual(q.portfolio,portfolio);assert.deepEqual(q.tournament,tournament);
    assert.equal(p.markets.BTCUSDT.candles.length,32);assert.equal(q.markets.BTCUSDT.recent15m.length,8);
    assert.deepEqual(p.markets.BTCUSDT.indicators,q.markets.BTCUSDT.indicators);
    assert.equal(Object.hasOwn(q,'news'),withNews);assert.equal(Object.hasOwn(p,'news'),withNews);
    assert.equal(a.max_completion_tokens,b.max_completion_tokens);
    assert.deepEqual(usage.at(-1),{requestBytes:Buffer.byteLength(small),promptTokens:1000,completionTokens:100,totalTokens:1100});
    console.log(`Fixture ${withNews?'withNews':'baseline'} bytes: ${Buffer.byteLength(raw)} -> ${Buffer.byteLength(small)}`);
  }
});
test('compact mode cannot be used in historical simulation or for other providers',async()=>{
  await assert.rejects(decideMulti(markets,portfolio,'groq','historical',COMPACT_INPUT),/restricted/);
  await assert.rejects(decideMulti(markets,portfolio,'ollama','demo',COMPACT_INPUT,undefined,undefined,undefined,tournament),/restricted/);
});
test('daily Groq quota error is not retried and does not leak raw body',async t=>{
  const previous=process.env.GROQ_API_KEY;process.env.GROQ_API_KEY='mock-key';t.after(()=>{if(previous===undefined)delete process.env.GROQ_API_KEY;else process.env.GROQ_API_KEY=previous;});
  let calls=0;
  t.mock.method(globalThis,'fetch',async()=>{calls++;return new Response('tokens per day (TPD) private-org-id',{status:429,headers:{'retry-after':'15'}});});
  await assert.rejects(decideMulti(markets,portfolio,'groq','demo',COMPACT_INPUT,undefined,undefined,undefined,tournament),e=>{assert.match(String(e),/tokens per day/);assert.doesNotMatch(String(e),/private-org-id/);return true;});
  assert.equal(calls,1);
});
