import { test } from 'node:test';
import assert from 'node:assert/strict';
import { DAY, featuresFromClosedDays, parseKrakenDaily, getKrakenDailyCloses } from './regime-daily.js';

const boundary = Date.parse('2026-12-25T00:00:00Z');
const now = boundary + 12 * 3_600_000;
function payload(count = 240) {
  const rows = Array.from({ length: count + 1 }, (_, i) => [
    (boundary - (count - i) * DAY) / 1000,
    '100', '110', '90', String(100 + i), '100', '1', 1,
  ]);
  return { error: [], result: { XBTUSDT: rows, last: boundary / 1000 } };
}
test('Kraken daily history uses UTC close timestamps, excludes the current day', () => {
  const raw = payload();
  const first = parseKrakenDaily(raw, now);
  assert.equal(first.length, 240);
  assert.deepEqual(first.at(-1), { at: boundary, close: 339 });
  raw.result.XBTUSDT.at(-1)![4] = '999999';
  assert.deepEqual(parseKrakenDaily(raw, now), first);
});
test('EMA uses SMA seeds and the same recursive formula as the historical backtest', () => {
  const rows = parseKrakenDaily(payload(), now);
  const f = featuresFromClosedDays(rows);
  assert.equal(f.get(rows[18].at)?.ema20, undefined);
  assert.equal(f.get(rows[19].at)?.ema20, 109.5);
  assert.equal(f.get(rows[49].at)?.ema50, 124.5);
  assert.equal(f.get(rows[198].at)?.ema200, undefined);
  assert.equal(f.get(rows[199].at)?.ema200, 199.5);
  assert.equal(f.get(rows[200].at)?.ema200, 199.5 + 2 / 201 * (300 - 199.5));
  assert.equal(f.get(rows[19].at)?.vol20, undefined);
  const returns = rows.slice(1, 21).map((r, i) => r.close / rows[i].close - 1);
  const mean = returns.reduce((a,b) => a+b, 0)/20;
  assert.equal(f.get(rows[20].at)?.vol20, Math.sqrt(returns.reduce((a,b) => a+(b-mean)**2, 0)/20));
});
test('later closes cannot alter previous features', () => {
  const rows = parseKrakenDaily(payload(), now);
  const short = featuresFromClosedDays(rows.slice(0, 205));
  const full = featuresFromClosedDays(rows);
  for (const [at, features] of short) assert.deepEqual(full.get(at), features);
});
test('rejects insufficient history, stale responses, missing days and invalid prices', () => {
  assert.throws(() => parseKrakenDaily(payload(199), now), /Insufficient/);
  assert.throws(() => parseKrakenDaily(payload(), now + DAY), /Stale/);
  const gap = payload(); gap.result.XBTUSDT.splice(50, 1);
  assert.throws(() => parseKrakenDaily(gap, now), /incomplete/);
  const invalid = payload(); invalid.result.XBTUSDT[20][4] = 'NaN';
  assert.throws(() => parseKrakenDaily(invalid, now), /Invalid/);
});
test('requests public BTC/USDT daily OHLC and rejects API errors', async t => {
  const mock = t.mock.method(globalThis, 'fetch', async (input: string | URL | Request) => {
    const u = new URL(String(input));
    assert.equal(u.hostname, 'api.kraken.com');
    assert.equal(u.pathname, '/0/public/OHLC');
    assert.equal(u.searchParams.get('pair'), 'XBTUSDT');
    assert.equal(u.searchParams.get('interval'), '1440');
    return new Response(JSON.stringify(payload()));
  });
  assert.equal((await getKrakenDailyCloses(now)).length, 240);
  mock.mock.mockImplementation(async () => new Response(JSON.stringify({error:['EGeneral:Invalid arguments'],result:{}})));
  await assert.rejects(getKrakenDailyCloses(now), /EGeneral/);
});
