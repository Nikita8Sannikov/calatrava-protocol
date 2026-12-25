import { test } from 'node:test';
import assert from 'node:assert/strict';
import { DAY, featuresFromClosedDays, targetFor } from './regime-daily.js';
import { advanceRegime, mergeClosedDays, validateRegime, regimeNames } from './regime-live.js';
import { INITIAL_BTC, symbols } from './tournament-core.js';
import type { Markets, Rules } from './tournament-core.js';

const start = Date.parse('2026-12-25T00:00:00Z');
const hour = 3_600_000;
const at = (t: number) => new Date(t).toISOString();
const slot = (t: number) => t / hour;
const rows = (day = start, direction = -1, count = 240) => Array.from({ length: count }, (_, i) => ({ at: day - (count - 1 - i) * DAY, close: 50000 + direction * i * 100 }));
const market = (price = 30000): Markets => {
  const m = () => ({ price, bid: price * .9999, ask: price * 1.0001, candles: [] as number[][] });
  return {BTCUSDT:m(), ETHUSDT:m(), SOLUSDT:m()};
};
const rules = Object.fromEntries(symbols.map(n => [n, { basePrecision: '0.00000001', quotePrecision: '0.000001', minOrderAmt: '1' }])) as Rules;
const source = async () => rows();

test('first bearish snapshot sells BTC, controls start together, and no intraday repeat or fetch', async () => {
  const q = await advanceRegime(undefined, market(), rules, at(start + hour), slot(start + hour), source);
  assert.equal(q.initialUSDT, INITIAL_BTC * 30000);
  assert.equal(q.history[0].decisionDelayMinutes, 60);
  for (const n of regimeNames.filter(n => n !== 'holdBTC')) assert.equal(q.portfolios[n].sells, 1);
  assert.equal(q.portfolios.holdBTC.positions.BTCUSDT, INITIAL_BTC);
  const later = await advanceRegime(q, market(31000), rules, at(start + 2 * hour), slot(start + 2 * hour), async () => { throw new Error('unexpected fetch'); });
  assert.equal(later.history.at(-1)!.decisionDay, null);
  assert.equal(later.portfolios.crossEMA50_200.sells, 1);
  assert.equal(later.history.at(-1)!.stats.holdBTC.equity, INITIAL_BTC * 31000);
  assert.equal(q.history.length, 1);
  validateRegime(later, later.lastSlot);
});
test('bullish snapshot stays in BTC and uses shared target function', async () => {
  const up = rows(start, 1);
  const q = await advanceRegime(undefined, market(), rules, at(start), slot(start), async () => up);
  for (const n of ['crossEMA50_200', 'priceEMA50Band', 'volatilityEMA50'] as const) {
    assert.equal(q.targets[n], targetFor(n, featuresFromClosedDays(up).get(start), true));
    assert.equal(q.portfolios[n].sells, 0);
  }
});
test('rolling daily history appends without changing the initial EMA seed', () => {
  const old = rows();
  const next = { at: start + DAY, close: 26000 };
  const combined = mergeClosedDays(old, [...old.slice(1), next], next.at);
  assert.deepEqual(combined, [...old, next]);
  assert.deepEqual(featuresFromClosedDays(combined).get(start), featuresFromClosedDays(old).get(start));
  assert.throws(() => mergeClosedDays(old, [...old.slice(1, -1), { ...old.at(-1)!, close: 1 }, next], next.at), /revised/);
});
test('next day can buy with full cash budget; controls do not reset', async () => {
  const q = await advanceRegime(undefined, market(), rules, at(start), slot(start), source);
  const next = { at: start + DAY, close: 2000000 };
  const q2 = await advanceRegime(q, market(), rules, at(next.at), slot(next.at), async () => [...rows().slice(1), next]);
  assert.equal(q2.portfolios.priceEMA50Band.buys, 1);
  assert.ok(q2.portfolios.priceEMA50Band.cash < 1);
  assert.equal(q2.portfolios.holdUSDT.sells, 1);
  assert.equal(q2.startedAt, q.startedAt);
  assert.equal(q2.history.length, 2);
});
test('rejects stale data, duplicate slots and preserves previous state on fetch failure', async () => {
  const q = await advanceRegime(undefined, market(), rules, at(start), slot(start), source);
  const before = JSON.stringify(q);
  await assert.rejects(advanceRegime(q, market(), rules, at(start), slot(start), source), /Duplicate/);
  await assert.rejects(advanceRegime(q, market(), rules, at(start + DAY), slot(start + DAY), source), /Missing/);
  await assert.rejects(advanceRegime(q, market(), rules, at(start + DAY), slot(start + DAY), async () => { throw new Error('network'); }), /network/);
  assert.equal(JSON.stringify(q), before);
});
test('missed days are logged but historical fills are not fabricated', async () => {
  const q = await advanceRegime(undefined, market(), rules, at(start), slot(start), source);
  const next = [{at:start+DAY,close:26000},{at:start+2*DAY,close:25500}];
  const q2 = await advanceRegime(q, market(), rules, at(start+2*DAY), slot(start+2*DAY), async () => [...rows().slice(2), ...next]);
  assert.equal(q2.history.at(-1)!.missedDays, 1);
  assert.equal(q2.history.length, 2);
});
