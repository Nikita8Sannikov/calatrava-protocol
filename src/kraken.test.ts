import { test } from 'node:test';
import assert from 'node:assert/strict';
import { getKrakenSnapshot } from './kraken.js';

const pairs=['XBTUSDT','ETHUSDT','SOLUSDT'];
test('Kraken mapping, volume, timestamps, closed candles and order limits', async t => {
  const current=Math.floor(Date.now()/900000)*900;
  const rows=Array.from({length:34},(_,i)=>[current-(33-i)*900,'100','102','98','101','999','12.5',10]);
  t.mock.method(globalThis,'fetch',async (input: string | URL | Request) => {
    const u=new URL(String(input));
    let result: unknown;
    if (u.pathname.endsWith('/Ticker')) result=Object.fromEntries(pairs.map(p=>[p,{a:['101'],b:['99'],c:['100']}]));
    else if (u.pathname.endsWith('/AssetPairs')) result=Object.fromEntries(pairs.map(p=>[p,{altname:p,status:'online',lot_decimals:8,cost_decimals:5,ordermin:'0.0001',costmin:'0.5'}]));
    else result={[u.searchParams.get('pair')!]:rows,last:current};
    return new Response(JSON.stringify({error:[],result}));
  });
  const {markets,rules}=await getKrakenSnapshot();
  assert.equal(markets.BTCUSDT.price,100);
  assert.equal(markets.BTCUSDT.candles.length,32);
  assert.equal(markets.BTCUSDT.candles.at(-1)![0],(current-900)*1000);
  assert.equal(markets.ETHUSDT.candles[0][5],12.5);
  assert.equal(rules.SOLUSDT.basePrecision,'0.00000001');
  assert.equal(rules.BTCUSDT.minBaseQty,'0.0001');
});
test('Kraken rejects API errors even with HTTP 200', async t=>{
  t.mock.method(globalThis,'fetch',async()=>new Response(JSON.stringify({error:['EGeneral:Invalid arguments'],result:{}})));
  await assert.rejects(getKrakenSnapshot(),/EGeneral/);
});
