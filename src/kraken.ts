import { symbols } from './tournament-core.js';
import type { Markets, Rules, Symbol } from './tournament-core.js';

const pairs: Record<Symbol, string> = { BTCUSDT: 'XBTUSDT', ETHUSDT: 'ETHUSDT', SOLUSDT: 'SOLUSDT' };
type Ticker = { a: string[]; b: string[]; c: string[] };
type PairInfo = { altname: string; status: string; lot_decimals: number; cost_decimals: number; ordermin: string; costmin: string };
async function request<T>(path: 'Ticker' | 'AssetPairs' | 'OHLC', params: Record<string,string>): Promise<T> {
  const res = await fetch(`https://api.kraken.com/0/public/${path}?${new URLSearchParams(params)}`, { signal: AbortSignal.timeout(15000), redirect: 'error' });
  if (!res.ok) throw new Error(`Kraken ${path} HTTP ${res.status}`);
  const data = await res.json() as { error: string[]; result: T };
  if (!Array.isArray(data.error) || data.error.length || !data.result) throw new Error(`Kraken ${path}: ${JSON.stringify(data.error)}`);
  return data.result;
}
function precision(n: number) {
  if (!Number.isInteger(n) || n < 0 || n > 12) throw new Error('Invalid Kraken precision');
  return (10 ** -n).toFixed(n);
}
export async function getKrakenSnapshot(): Promise<{ markets: Markets; rules: Rules }> {
  const pair = symbols.map(s => pairs[s]).join(',');
  const now = Date.now();
  const [tickers, info, ...ohlc] = await Promise.all([
    request<Record<string,Ticker>>('Ticker', {pair}),
    request<Record<string,PairInfo>>('AssetPairs', {pair}),
    ...symbols.map(s => request<Record<string,unknown>>('OHLC', {pair:pairs[s], interval:'15', since:String(Math.floor(now/1000)-34*900)})),
  ] as const);
  const markets = {} as Markets, rules = {} as Rules;
  for (const [i,s] of symbols.entries()) {
    const p = pairs[s];
    const found = Object.entries(info).filter(([,v]) => v.altname === p);
    if (found.length !== 1) throw new Error(`Kraken missing pair ${p}`);
    const [key, r] = found[0];
    const t = tickers[key] ?? tickers[p];
    if (!t || r.status !== 'online') throw new Error(`Kraken ${p} unavailable`);
    const bid = Number(t.b[0]), ask = Number(t.a[0]), price = Number(t.c[0]);
    if (![bid,ask,price].every(v=>Number.isFinite(v)&&v>0) || bid>ask) throw new Error(`Invalid Kraken ticker ${p}`);
    const raw = ohlc[i][key] ?? ohlc[i][p];
    if (!Array.isArray(raw) || raw.length < 33 || raw.some(c=>!Array.isArray(c)||c.length!==8)) throw new Error(`Invalid Kraken OHLC ${p}`);
    // Kraken always includes the unfinished last candle; volume is index 6, not VWAP at index 5.
    const candles = raw.slice(0,-1).map(c=>[Number(c[0])*1000,...c.slice(1,5).map(Number),Number(c[6])])
      .filter(c=>c[0]+900000<=now).slice(-32);
    if (candles.length!==32 || candles.some((c,j)=>c.some(v=>!Number.isFinite(v)) || c.slice(1,5).some(v=>v<=0) || c[5]<0 || c[0]%900000!==0 || (j>0 && c[0]-candles[j-1][0]!==900000))) throw new Error(`Incomplete Kraken candles ${p}`);
    if (now-(candles.at(-1)![0]+900000)>=900000) throw new Error(`Stale Kraken candles ${p}`);
    if (![r.ordermin,r.costmin].every(v=>Number.isFinite(Number(v))&&Number(v)>0)) throw new Error(`Invalid Kraken order limits ${p}`);
    markets[s] = {price,bid,ask,candles};
    rules[s] = {basePrecision:precision(r.lot_decimals),quotePrecision:precision(r.cost_decimals),minOrderAmt:r.costmin,minBaseQty:r.ordermin};
  }
  return {markets,rules};
}
