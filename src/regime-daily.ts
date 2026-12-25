// Shared daily indicators for historical and paper-trading regime strategies.
export const DAY = 86_400_000;
export type ClosedDay = { at: number; close: number }; // UTC close boundary, milliseconds
export type Daily = { close: number; ema20?: number; ema50?: number; ema200?: number; vol20?: number; days: number };

export function featuresFromClosedDays(rows: readonly ClosedDay[]): Map<number, Daily> {
  const output = new Map<number, Daily>();
  const closes: number[] = [], returns: number[] = [];
  const periods = [20, 50, 200] as const;
  const ema: Partial<Record<typeof periods[number], number>> = {};
  for (const [i, { at, close }] of rows.entries()) {
    if (!Number.isSafeInteger(at) || at % DAY !== 0 || !Number.isFinite(close) || close <= 0 ||
        (i > 0 && at - rows[i - 1].at !== DAY)) throw new Error('Invalid or missing closed UTC day');
    const prev = closes.at(-1);
    if (prev !== undefined) returns.push(close / prev - 1);
    closes.push(close);
    for (const n of periods) {
      if (closes.length === n) ema[n] = closes.slice(-n).reduce((a, b) => a + b, 0) / n;
      else if (ema[n] !== undefined) ema[n] = ema[n]! + 2 / (n + 1) * (close - ema[n]!);
    }
    const rr = returns.slice(-20), avg = rr.reduce((a, b) => a + b, 0) / Math.max(1, rr.length);
    const vol20 = rr.length === 20 ? Math.sqrt(rr.reduce((a, b) => a + (b - avg) ** 2, 0) / 20) : undefined;
    output.set(at, { close, ema20: ema[20], ema50: ema[50], ema200: ema[200], vol20, days: closes.length });
  }
  return output;
}

// Kraken's final OHLC row is always unfinished. Never include it in signals.
// Require complete, contiguous UTC history ending at today's UTC boundary.
export function parseKrakenDaily(raw: unknown, now: number): ClosedDay[] {
  if (!Number.isFinite(now)) throw new Error('Invalid daily timestamp');
  if (!raw || typeof raw !== 'object' || Array.isArray(raw)) throw new Error('Invalid Kraken daily response');
  const data = raw as { error?: unknown; result?: unknown };
  if (!Array.isArray(data.error) || data.error.length) throw new Error(`Kraken daily OHLC: ${JSON.stringify(data.error)}`);
  if (!data.result || typeof data.result !== 'object' || Array.isArray(data.result)) throw new Error('Invalid Kraken daily result');
  const pairs = Object.entries(data.result).filter(([key]) => key !== 'last');
  if (pairs.length !== 1 || !Array.isArray(pairs[0][1])) throw new Error('Invalid Kraken daily pair');
  const rows: unknown[] = pairs[0][1];
  const boundary = Math.floor(now / DAY) * DAY;
  if (rows.length < 201) throw new Error('Insufficient Kraken daily history for EMA200');
  const current = rows.at(-1);
  if (!Array.isArray(current) || current.length !== 8 || Number(current[0]) * 1000 !== boundary) throw new Error('Stale or invalid current Kraken day');
  const closed = rows.slice(0, -1).map(row => {
    if (!Array.isArray(row) || row.length !== 8) throw new Error('Invalid Kraken daily candle');
    const start = Number(row[0]) * 1000;
    const close = Number(row[4]);
    if (!Number.isSafeInteger(start) || start % DAY !== 0 || start + DAY > boundary || !Number.isFinite(close) || close <= 0) throw new Error('Invalid or unclosed Kraken daily candle');
    return { at: start + DAY, close };
  });
  if (closed.at(-1)?.at !== boundary || closed.some((r, i) => i > 0 && r.at - closed[i - 1].at !== DAY)) throw new Error('Stale or incomplete Kraken daily history');
  return closed;
}

export async function getKrakenDailyCloses(now = Date.now()): Promise<ClosedDay[]> {
  const params = new URLSearchParams({ pair: 'XBTUSDT', interval: '1440' });
  const response = await fetch(`https://api.kraken.com/0/public/OHLC?${params}`, {
    signal: AbortSignal.timeout(15_000), redirect: 'error',
  });
  if (!response.ok) throw new Error(`Kraken daily OHLC HTTP ${response.status}`);
  return parseKrakenDaily(await response.json(), now);
}

// Hysteresis: inside a band, preserve the previous target instead of churning.
export function targetFor(n:string,d:Daily|undefined,previous:boolean):boolean|undefined{
  if(!d)return undefined;
  let x:number,band=0;
  switch(n){
    case 'priceEMA20':if(d.ema20===undefined)return undefined;x=d.close/d.ema20-1;break;
    case 'priceEMA50Band':if(d.ema50===undefined)return undefined;x=d.close/d.ema50-1;band=.02;break;
    case 'crossEMA20_50':if(d.ema20===undefined||d.ema50===undefined)return undefined;x=d.ema20/d.ema50-1;break;
    case 'crossEMA50_200':if(d.ema50===undefined||d.ema200===undefined)return undefined;x=d.ema50/d.ema200-1;break;
    case 'volatilityEMA50':if(d.ema50===undefined||d.vol20===undefined)return undefined;x=d.close/d.ema50-1;band=Math.max(.01,d.vol20);break;
    default:throw new Error('Not a timing strategy');
  }
  return x>band?true:x< -band?false:previous;
}
