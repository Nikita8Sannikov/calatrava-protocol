"""Read-only, resumable Bybit linear BTCUSDT historical data acquisition."""
import argparse
import hashlib
import json
import math
import time
from datetime import datetime, timezone
from pathlib import Path
from urllib.parse import urlencode
from urllib.request import Request, urlopen
from urllib.error import HTTPError, URLError

BAR = 900_000
HOUR = 3_600_000
BASE = 'https://api.bybit.com'
SYMBOL = 'BTCUSDT'


def ms(s):
    d = datetime.fromisoformat(s.replace('Z', '+00:00'))
    if d.tzinfo is None:
        d = d.replace(tzinfo=timezone.utc)
    return int(d.timestamp() * 1000)


def utc(t):
    return datetime.fromtimestamp(t / 1000, timezone.utc).isoformat()


def atomic(path, obj):
    tmp = path.with_suffix(path.suffix + '.tmp')
    tmp.write_text(json.dumps(obj, separators=(',', ':'), allow_nan=False), encoding='utf-8')
    tmp.replace(path)


def request(endpoint, **params):
    if not endpoint.startswith('/v5/market/'):
        raise ValueError('Public market endpoints only')
    url = BASE + endpoint + '?' + urlencode({'category': 'linear', 'symbol': SYMBOL, **params})
    for attempt in range(6):
        try:
            time.sleep(.15)
            with urlopen(Request(url, headers={'User-Agent': 'CalatravaResearch/0.2'}), timeout=40) as res:
                obj = json.load(res)
            if obj.get('retCode') == 0:
                return obj['result']
            if obj.get('retCode') not in (10000, 10006, 10016):
                raise ValueError(f'{endpoint}: {obj.get("retCode")} {obj.get("retMsg")}')
            error = RuntimeError(str(obj.get('retMsg')))
        except HTTPError as e:
            if e.code not in (429, 500, 502, 503, 504):
                raise
            error = e
        except (URLError, TimeoutError) as e:
            error = e
        if attempt == 5:
            raise RuntimeError(f'{endpoint} retry limit') from error
        time.sleep(min(30, 2 ** attempt))


def checked_rows(raw, start, end, mark):
    result = []
    for row in raw:
        if len(row) != (5 if mark else 7):
            raise ValueError('Unexpected kline format')
        t = int(row[0]); values = list(map(float, row[1:]))
        o, h, l, c = values[:4]
        if not all(map(math.isfinite, values)) or min(o,h,l,c) <= 0 or h < max(o,c) or l > min(o,c) or any(v < 0 for v in values[4:]):
            raise ValueError(f'Invalid OHLCV {utc(t)}')
        result.append([t, *values])
    result.sort(key=lambda r:r[0])
    expected = list(range(start,end,BAR))
    if [r[0] for r in result] != expected:
        raise ValueError(f'Missing, duplicate or unexpected candles in {utc(start)} - {utc(end)}: expected {len(expected)}, got {len(result)}')
    return result


def klines(cache, start, end, mark, get=request):
    name = 'mark' if mark else 'trade'
    endpoint = '/v5/market/mark-price-kline' if mark else '/v5/market/kline'
    rows = []
    for i, lo in enumerate(range(start, end, 1000 * BAR)):
        hi = min(end, lo + 1000 * BAR)
        path = cache / f'{name}-{lo}-{hi}.json'
        if path.exists():
            raw = json.loads(path.read_text())
        else:
            raw = get(endpoint, interval=15, start=lo, end=hi-1, limit=1000)['list']
            checked_rows(raw, lo, hi, mark)
            atomic(path, raw)
        rows.extend(checked_rows(raw, lo, hi, mark))
        if i % 20 == 0 or hi == end:
            print(f'{name}: {len(rows)}/{(end-start)//BAR}', flush=True)
    return rows


def funding(cache, start, end, get=request):
    cursor = end - 1
    result = {}
    while cursor >= start:
        path = cache / f'funding-before-{cursor}.json'
        raw = json.loads(path.read_text()) if path.exists() else get('/v5/market/funding/history', endTime=cursor, limit=200)['list']
        if not raw:
            raise ValueError(f'Funding history exhausted before {utc(start)}')
        page = {}
        for row in raw:
            t = int(row['fundingRateTimestamp']); rate = float(row['fundingRate'])
            if row.get('symbol') != SYMBOL or not math.isfinite(rate) or t > cursor or t in page:
                raise ValueError('Invalid funding response')
            page[t] = rate
        if not path.exists(): atomic(path, raw)
        for t, rate in page.items():
            if start <= t < end:
                if t in result: raise ValueError('Duplicate funding event')
                result[t] = rate
        cursor = min(page) - 1
        if len(result) % 1000 < 200: print(f'funding: {len(result)}', flush=True)
    events = sorted(result.items())
    if not events: raise ValueError('No funding events')
    gaps = [(a,b,(b-a)/HOUR) for a,b in zip([start]+[x[0] for x in events], [x[0] for x in events]+[end]) if b-a>8*HOUR]
    return events, gaps


def run(start, end, out, allow_funding_gaps=False):
    if start >= end or start % BAR or end % BAR or end > int(time.time()*1000)//BAR*BAR:
        raise ValueError('Need aligned past interval [start, end), closed candles only')
    out.mkdir(parents=True, exist_ok=True)
    cache=out/'pages'; cache.mkdir(exist_ok=True)
    trade=klines(cache,start,end,False); mark=klines(cache,start,end,True)
    if [r[0] for r in trade] != [r[0] for r in mark]: raise ValueError('Trade/mark timestamp mismatch')
    events,gaps=funding(cache,start,end)
    if gaps and not allow_funding_gaps:
        raise ValueError(f'Funding gaps >8h (may be interval changes; investigate): {gaps[:10]}')
    instrument=request('/v5/market/instruments-info')['list']
    risk=[]; cursor=None; seen=set()
    while True:
        page=request('/v5/market/risk-limit', **({'cursor':cursor} if cursor else {}))
        risk.extend(x for x in page['list'] if x.get('symbol')==SYMBOL)
        cursor=page.get('nextPageCursor')
        if not cursor: break
        if cursor in seen: raise ValueError('Risk pagination loop')
        seen.add(cursor)
    if len(instrument)!=1 or instrument[0].get('symbol')!=SYMBOL or not risk:
        raise ValueError('Missing instrument or risk metadata')
    dataset={'version':1,'source':BASE,'category':'linear','symbol':SYMBOL,'start':start,'endExclusive':end,'intervalMs':BAR,'trade':trade,'mark':mark,'funding':events,'fundingGapsOver8h':gaps,'rulesSnapshot':{'observedAt':utc(int(time.time()*1000)),'instrument':instrument[0],'riskTiers':risk,'historicalRulesVerified':False}}
    path=out/'bybit-linear-btcusdt.json'; atomic(path,dataset)
    report={'file':str(path),'sha256':hashlib.sha256(path.read_bytes()).hexdigest(),'start':utc(start),'endExclusive':utc(end),'tradeBars':len(trade),'markBars':len(mark),'fundingEvents':len(events),'fundingGapsOver8h':gaps,'lotSizeFilter':instrument[0].get('lotSizeFilter'),'fundingIntervalMinutesNow':instrument[0].get('fundingInterval'),'riskTiers':risk[:1],'historicalRulesVerified':False}
    atomic(out/'manifest.json',report); print(json.dumps(report,indent=2),flush=True)


if __name__=='__main__':
    p=argparse.ArgumentParser(description=__doc__)
    p.add_argument('--start',default='2023-01-01'); p.add_argument('--end',default='2026-12-24T00:15:00Z')
    p.add_argument('--out',type=Path,default=Path('backtests/bybit-futures-v02'))
    p.add_argument('--allow-funding-gaps',action='store_true',help='Diagnostic export only; never treat missing funding as zero')
    a=p.parse_args(); run(ms(a.start),ms(a.end),a.out,a.allow_funding_gaps)
