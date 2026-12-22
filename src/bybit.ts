import { createHmac } from 'node:crypto';
import { config } from './config.js';

type Params = Record<string, string | number>;
type Response<T> = { retCode: number; retMsg: string; result: T };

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
  if (data.retCode !== 0) throw new Error(`Bybit ${data.retCode}: ${data.retMsg}`);
  return data.result;
}

const market = { category: 'spot', symbol: config.symbol };

export type Market = { price: number; bid: number; ask: number; candles: number[][] };
export async function getMarket(): Promise<Market> {
  const [ticker, kline] = await Promise.all([
    request<{ list: { lastPrice: string; bid1Price: string; ask1Price: string }[] }>('GET', '/v5/market/tickers', market),
    request<{ list: string[][] }>('GET', '/v5/market/kline', { ...market, interval: '15', limit: 33 }),
  ]);
  const t = ticker.list[0];
  if (!t) throw new Error('No BTC ticker');
  const price = Number(t.lastPrice), bid = Number(t.bid1Price), ask = Number(t.ask1Price);
  const candles = kline.list.filter(c => Number(c[0]) + 900_000 <= Date.now())
    .reverse().map(c => c.slice(0, 6).map(Number));
  if (![price, bid, ask].every(v => Number.isFinite(v) && v > 0) || bid > ask || candles.length < 20 || candles.some(c => c.length !== 6 || c.some(v => !Number.isFinite(v)))) {
    throw new Error('Invalid market data');
  }
  return { price, bid, ask, candles };
}

export async function getBalance() {
  return request<{ list: { coin: { coin: string; walletBalance: string }[] }[] }>('GET', '/v5/account/wallet-balance', { accountType: 'UNIFIED', coin: 'USDT,BTC' }, true);
}

export async function getRules() {
  const data = await request<{ list: { status: string; lotSizeFilter: { basePrecision: string; quotePrecision: string; minOrderAmt: string } }[] }>('GET', '/v5/market/instruments-info', market);
  const item = data.list[0];
  if (!item || item.status !== 'Trading') throw new Error('BTCUSDT is not trading');
  const rules = item.lotSizeFilter;
  if (![rules.basePrecision, rules.quotePrecision, rules.minOrderAmt].every(v => Number.isFinite(Number(v)) && Number(v) > 0)) throw new Error('Invalid instrument rules');
  return rules;
}

export async function placeOrder(side: 'BUY' | 'SELL', qty: string, link: string) {
  return request<{ orderId: string; orderLinkId: string }>('POST', '/v5/order/create', {
    ...market, side: side === 'BUY' ? 'Buy' : 'Sell', orderType: 'Market',
    qty, marketUnit: side === 'BUY' ? 'quoteCoin' : 'baseCoin',
    isLeverage: 0, orderLinkId: link,
  }, true);
}

export type Order = {
  orderLinkId: string; side: string; orderStatus: string;
  cumExecQty: string; cumExecValue: string;
  cumFeeDetail?: Record<string, string>;
};
export async function getOrder(link: string): Promise<Order | undefined> {
  const params = { ...market, orderLinkId: link };
  const recent = await request<{ list: Order[] }>('GET', '/v5/order/realtime', params, true);
  if (recent.list[0]) return recent.list[0];
  const history = await request<{ list: Order[] }>('GET', '/v5/order/history', params, true);
  return history.list[0];
}
