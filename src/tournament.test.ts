import { test } from 'node:test';
import assert from 'node:assert/strict';
import { newPortfolio, execute, mark, equity, symbols, INITIAL_BTC, FEE, SLIPPAGE } from './tournament-core.js';
import type { Markets, Rules } from './tournament-core.js';
const markets = Object.fromEntries(symbols.map(s => [s, { price: s === 'BTCUSDT' ? 50000 : 100, bid: s === 'BTCUSDT' ? 49999 : 99, ask: s === 'BTCUSDT' ? 50001 : 101, candles: [] as number[][] }])) as Markets;
const rules = Object.fromEntries(symbols.map(s => [s, { basePrecision: '0.000001', quotePrecision: '0.000001', minOrderAmt: '5' }])) as Rules;
const at = '2026-12-24T11:00:00Z';
const hold = { action: 'HOLD', symbol: null, reason: 'test' } as const;
const buy = { action: 'BUY', symbol: 'ETHUSDT', reason: 'test' } as const;
const sell = { action: 'SELL', symbol: 'BTCUSDT', reason: 'test' } as const;
const fresh = () => newPortfolio(markets.BTCUSDT.price);
const close = (a: number, b: number) => assert.ok(Math.abs(a-b)<1e-8, `${a} != ${b}`);
test('each portfolio starts with 0.0011 BTC and no USDT', () => {
  const a=fresh(), b=fresh();
  close(a.positions.BTCUSDT, INITIAL_BTC); close(a.cash, 0); close(equity(a,markets), 55);
  assert.match(execute(a,buy,markets,rules,at).outcome,/skipped/);
  assert.deepEqual(b,fresh()); close(a.positions.BTCUSDT, INITIAL_BTC);
});
test('initial BTC sell charges fee and slippage, hold arm unchanged', () => {
  const a=fresh(), b=fresh();
  const fill=execute(a,sell,markets,rules,at);
  close(fill.executionPrice!,49999*(1-SLIPPAGE)); close(a.cash,fill.valueUSDT!*(1-FEE));
  close(a.fees,fill.valueUSDT!*FEE); close(a.positions.BTCUSDT,0); assert.equal(a.sells,1);
  assert.match(execute(a,sell,markets,rules,at).outcome,/skipped/);
  execute(b,hold,markets,rules,at); close(b.positions.BTCUSDT,INITIAL_BTC); close(b.fees,0); close(b.cash,0);
});
test('buy after sale uses at most 10 USDT including fees', () => {
  const a=fresh(); execute(a,sell,markets,rules,at); const before=a.cash, fees=a.fees;
  const fill=execute(a,buy,markets,rules,at);
  close(fill.executionPrice!,101*(1+SLIPPAGE)); close(a.cash,before-fill.valueUSDT!*(1+FEE));
  close(a.fees,fees+fill.valueUSDT!*FEE); assert.ok(before-a.cash<=10 && before-a.cash>9.99);
  assert.equal(a.buys,1); assert.ok(a.cash>=0);
});
test('hold BTC retains BTC-equivalent equity despite USD drawdown', () => {
  const a=fresh(); const lower={...markets,BTCUSDT:{...markets.BTCUSDT,price:40000}};
  close(mark(a,lower),44); close(a.maxDrawdownPct,20); close(a.maxDrawdownBtcPct,0);
  close(equity(a,lower)/lower.BTCUSDT.price,INITIAL_BTC);
});
test('USDT reserve gains BTC-equivalent value when BTC falls', () => {
  const a=fresh(); execute(a,sell,markets,rules,at); mark(a,markets);
  const lower={...markets,BTCUSDT:{...markets.BTCUSDT,price:40000}};
  assert.ok(mark(a,lower)/lower.BTCUSDT.price>INITIAL_BTC); assert.ok(a.maxDrawdownBtcPct>0);
  for(let i=0;i<12;i++) execute(a,hold,markets,rules,at);
  assert.equal(a.memory.length,8); assert.equal(a.sells,1);
});
test('Kraken minimum base quantity blocks too-small orders', () => {
  const p=fresh(); execute(p,sell,markets,rules,at);
  const restricted={...rules,ETHUSDT:{...rules.ETHUSDT,minBaseQty:'1'}};
  const before=p.cash;
  assert.match(execute(p,buy,markets,restricted,at).outcome,/skipped/);
  close(p.cash,before);
});
