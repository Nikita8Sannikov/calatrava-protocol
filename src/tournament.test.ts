import { test } from 'node:test';
import assert from 'node:assert/strict';
import { newPortfolio, execute, mark, equity, symbols, FEE, SLIPPAGE } from './tournament-core.js';
import type { Markets, Rules } from './tournament-core.js';
const markets = Object.fromEntries(symbols.map(s => [s, { price: 100, bid: 99, ask: 101, candles: [] as number[][] }])) as Markets;
const rules = Object.fromEntries(symbols.map(s => [s, { basePrecision: '0.000001', quotePrecision: '0.000001', minOrderAmt: '5' }])) as Rules;
const at = '2026-12-24T11:00:00Z';
const buy = { action: 'BUY', symbol: 'BTCUSDT', reason: 'test' } as const;
const sell = { action: 'SELL', symbol: 'BTCUSDT', reason: 'test' } as const;
const close = (a: number, b: number) => assert.ok(Math.abs(a-b)<1e-8, `${a} != ${b}`);
test('buy includes commission and spread/slippage, independent portfolio unchanged', () => {
  const a = newPortfolio(), b = newPortfolio();
  const fill = execute(a, buy, markets, rules, at);
  assert.equal(fill.outcome, 'simulated fill');
  close(fill.executionPrice!, 101*(1+SLIPPAGE));
  close(a.cash, 50-fill.valueUSDT!*(1+FEE));
  close(a.fees, fill.valueUSDT!*FEE);
  assert.ok(a.cash >= 40 && a.cash < 40.001);
  assert.equal(a.buys,1); assert.deepEqual(b,newPortfolio());
  assert.ok(equity(a,markets)<50);
});
test('sell adds net proceeds; invalid sell is skipped', () => {
  const a = newPortfolio();
  assert.match(execute(a,sell,markets,rules,at).outcome,/skipped/);
  execute(a,buy,markets,rules,at);
  const before = a.cash, fees = a.fees;
  const fill = execute(a,sell,markets,rules,at);
  close(fill.executionPrice!,99*(1-SLIPPAGE));
  close(a.cash,before+fill.valueUSDT!*(1-FEE));
  close(a.fees,fees+fill.valueUSDT!*FEE);
  close(a.positions.BTCUSDT,0); assert.equal(a.sells,1);
});
test('benchmark spends at most 50; no negative cash, insufficient buy skipped', () => {
  const a = newPortfolio();
  execute(a,buy,markets,rules,at,50);
  assert.ok(a.cash>=0 && a.cash<0.001);
  assert.match(execute(a,buy,markets,rules,at).outcome,/skipped/);
  assert.equal(a.buys,1);
});
test('drawdown and recent history', () => {
  const a = newPortfolio();
  execute(a,buy,markets,rules,at); mark(a,markets);
  const lower = {...markets,BTCUSDT:{...markets.BTCUSDT,price:50}};
  const value=mark(a,lower); close(a.maxDrawdownPct,(1-value/50)*100);
  for(let i=0;i<12;i++) execute(a,{action:'HOLD',symbol:null,reason:'test'},markets,rules,at);
  assert.equal(a.memory.length,8); assert.equal(a.buys,1);
});
