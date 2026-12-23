import { createHmac } from 'node:crypto';
import { config } from './config.js';

type Params = Record<string, string | number>;
type Response<T> = { retCode: number; retMsg: string; result: T };

export class BybitError extends Error {
  constructor(public readonly code: number, message: string) {
    super(`Bybit ${code}: ${message}`);
    this.name = 'BybitError';
  }
}

async function request<T>(method: 'GET' | 'POST', path: string, params: Params, auth = false): Promise<T> {
  const query = new URLSearchParams(Object.entries(params).map(([k, v]) => [k, String(v)])).toString();
  const payload = method === 'GET' ? query : JSON.stringify(params);
  const headers: Record<string, string> = { 'Content-Type': 'application/json' };
  if (auth) {
    const timestamp = String(Date.now());
    const window = '5000';
    const signature = createHmac('sha256', config.bybitSecret)
      .update(timestamp + config.bybitKey + window + payload).digest('hex');
    Object.assign(headers, {
      'X-BAPI-API-KEY': config.bybitKey,
      'X-BAPI-TIMESTAMP': timestamp,
      'X-BAPI-RECV-WINDOW': window,
      'X-BAPI-SIGN': signature,
      'X-BAPI-SIGN-TYPE': '2',
    });
  }
  const res = await fetch(config.bybitUrl + path + (method === 'GET' && query ? `?${query}` : ''), {
    method, headers, body: method === 'POST' ? payload : undefined,
    signal: AbortSignal.timeout(15_000), redirect: 'error',
  });
  if (!res.ok) throw new Error(`Bybit HTTP ${res.status}`);
  const data = await res.json() as Response<T>;
  if (data.retCode !== 0) throw new BybitError(data.retCode, data.retMsg);
  return data.result;
}

const market = { category: 'spot', symbol: config.symbol };

export type Market = { price: number; bid: number; ask: number; candles: number[][] };
export async function getMarket(symbol: string = config.symbol): Promise<Market> {
  const market = { category: 'spot', symbol };
  const [ticker, kline] = await Promise.all([
    request<{ list: { lastPrice: string; bid1Price: string; ask1Price: string }[] }>('GET', '/v5/market/tickers', market),
    request<{ list: string[][] }>('GET', '/v5/market/kline', { ...market, interval: '15', limit: 33 }),
  ]);
  const t = ticker.list[0];
  if (!t) throw new Error(`No ${symbol} ticker`);
  const price = Number(t.lastPrice), bid = Number(t.bid1Price), ask = Number(t.ask1Price);
  const candles = kline.list.filter(c => Number(c[0]) + 900_000 <= Date.now())
    .reverse().map(c => c.slice(0, 6).map(Number));
  if (![price, bid, ask].every(v => Number.isFinite(v) && v > 0) || bid > ask || candles.length < 20 || candles.some(c => c.length !== 6 || c.some(v => !Number.isFinite(v)))) {
    throw new Error('Invalid market data');
  }
  return { price, bid, ask, candles };
}

export async function getBalance(coins = 'USDT,BTC') {
  return request<{ list: { coin: { coin: string; walletBalance: string; locked?: string; spotBorrow?: string }[] }[] }>('GET', '/v5/account/wallet-balance', { accountType: 'UNIFIED', coin: coins }, true);
}

export async function getRules(symbol: string = config.symbol) {
  const data = await request<{ list: { status: string; lotSizeFilter: { basePrecision: string; quotePrecision: string; minOrderAmt: string } }[] }>('GET', '/v5/market/instruments-info', { ...market, symbol });
  const item = data.list[0];
  if (!item || item.status !== 'Trading') throw new Error(`${symbol} is not trading`);
  const rules = item.lotSizeFilter;
  if (![rules.basePrecision, rules.quotePrecision, rules.minOrderAmt].every(v => Number.isFinite(Number(v)) && Number(v) > 0)) throw new Error('Invalid instrument rules');
  return rules;
}

export async function placeOrder(side: 'BUY' | 'SELL', qty: string, link: string, symbol: string = config.symbol) {
  return request<{ orderId: string; orderLinkId: string }>('POST', '/v5/order/create', {
    ...market, symbol, side: side === 'BUY' ? 'Buy' : 'Sell', orderType: 'Market',
    qty, marketUnit: side === 'BUY' ? 'quoteCoin' : 'baseCoin',
    isLeverage: 0, orderLinkId: link,
  }, true);
}

export type Order = {
  orderLinkId: string; side: string; orderStatus: string; symbol?: string;
  cumExecQty: string; cumExecValue: string;
  cumFeeDetail?: Record<string, string>;
};
export async function getOrder(link: string, symbol: string = config.symbol): Promise<Order | undefined> {
  const params = { ...market, symbol, orderLinkId: link };
  const recent = await request<{ list: Order[] }>('GET', '/v5/order/realtime', params, true);
  if (recent.list[0]) return recent.list[0];
  const history = await request<{ list: Order[] }>('GET', '/v5/order/history', params, true);
  return history.list[0];
}

// Public market data only; no account credentials or order endpoints.
export async function getHistoricalCandles(start: number, end: number, symbol: string = config.symbol): Promise<number[][]> {
  const step = 900_000;
  if (start % step || end % step || start >= end) throw new Error('Invalid history range');
  const candles: number[][] = [];
  for (let from = start; from < end; from += step * 1000) {
    const until = Math.min(end, from + step * 1000);
    const data = await request<{ list: string[][] }>('GET', '/v5/market/kline', {
      ...market, symbol, interval: '15', start: from, end: until - 1, limit: 1000,
    });
    candles.push(...data.list.map(c => c.slice(0, 6).map(Number)));
  }
  candles.sort((a, b) => a[0] - b[0]);
  if (candles.length !== (end - start) / step || candles.some((c, i) =>
    c.length !== 6 || c.some(v => !Number.isFinite(v)) || c[0] !== start + i * step ||
    c.slice(1, 5).some(v => v <= 0) || c[5] < 0)) throw new Error('Incomplete or invalid historical candles');
  return candles;
}
