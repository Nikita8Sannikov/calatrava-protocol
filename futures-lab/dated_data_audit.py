"""Read-only availability probe for expired USDT linear futures; no simulated trades."""
import argparse
import json
import math
import re
import time
from pathlib import Path
from urllib.parse import urlencode
from urllib.request import Request, urlopen
from urllib.error import HTTPError, URLError
from download_bybit_history import BAR, ms, utc, atomic, checked_rows

DAY = 96 * BAR
START = ms('2024-01-01T00:00:00Z')
END = ms('2026-12-24T00:00:00Z')
BASE = 'https://api.bybit.com'
ALLOWED = {'/v5/market/delivery-price','/v5/market/instruments-info','/v5/market/kline','/v5/market/mark-price-kline'}
PATTERN = re.compile(r'^(BTC|ETH|SOL)USDT[-_][0-9A-Z]+$')


def request(endpoint, **params):
    if endpoint not in ALLOWED:
        raise ValueError('Only public market endpoints')
    url = BASE + endpoint + '?' + urlencode({'category':'linear', **params})
    for attempt in range(4):
        try:
            time.sleep(.15)
            with urlopen(Request(url, headers={'User-Agent':'CalatravaResearch/1.4'}), timeout=30) as response:
                body = json.load(response)
            if body.get('retCode') == 0:
                result = body['result']
                if result.get('category', 'linear') != 'linear':
                    raise ValueError('Wrong category')
                return result
            if body.get('retCode') not in (10000,10006,10016):
                raise ValueError(f"API {body.get('retCode')}: {body.get('retMsg')}")
            err = RuntimeError(str(body.get('retMsg')))
        except HTTPError as e:
            if e.code not in (429,500,502,503,504):
                raise
            err = e
        except (URLError, TimeoutError) as e:
            err = e
        if attempt < 3:
            time.sleep(2**attempt)
    raise RuntimeError('Public API retry limit') from err


def deliveries(get=request):
    rows, cursors = {}, set()
    cursor = ''
    for _ in range(100):
        page = get('/v5/market/delivery-price', settleCoin='USDT', limit=200,
                   **({'cursor':cursor} if cursor else {}))
        for row in page['list']:
            symbol = row['symbol']
            if not PATTERN.fullmatch(symbol):
                continue
            t, price = int(row['deliveryTime']), float(row['deliveryPrice'])
            if not START <= t < END:
                continue
            if not math.isfinite(price) or price <= 0:
                raise ValueError('Invalid settlement price')
            item = {'symbol':symbol,'deliveryTime':t,'deliveryPrice':price}
            if symbol in rows and rows[symbol] != item:
                raise ValueError('Conflicting settlement records')
            rows[symbol] = item
        cursor = page.get('nextPageCursor','')
        if not cursor:
            return sorted(rows.values(), key=lambda x:(x['deliveryTime'],x['symbol']))
        if cursor in cursors:
            raise ValueError('Repeated cursor')
        cursors.add(cursor)
    raise ValueError('Pagination cap; discovery incomplete')


def probe(row, get=request):
    symbol, t = row['symbol'], row['deliveryTime']
    # Seven days, ending seven days before expiry. Probe only, not full history.
    hi = (t - 7*DAY)//BAR*BAR
    lo = hi - 7*DAY
    out = {**row,'probeStart':utc(lo),'probeEndExclusive':utc(hi),'expectedBars':672}
    try:
        items = get('/v5/market/instruments-info', symbol=symbol)['list']
        candidates = [x for x in items if x.get('symbol') == symbol and x.get('contractType') == 'LinearFutures' and x.get('settleCoin') == 'USDT' and int(x.get('deliveryTime') or 0)==t]
        out['instrument'] = candidates[0] if len(candidates)==1 else None
    except Exception as e:
        out['instrument']=None; out['instrumentError']=str(e)
    for name, endpoint in [('trade','/v5/market/kline'),('mark','/v5/market/mark-price-kline')]:
        try:
            raw = get(endpoint,symbol=symbol,interval=15,start=lo,end=hi-1,limit=1000)['list']
            out[name+'Returned']=len(raw)
            checked_rows(raw,lo,hi,name=='mark')
            out[name+'Complete']=True
        except Exception as e:
            out[name+'Complete']=False; out[name+'Error']=str(e)
    out['probeComplete']=out['tradeComplete'] and out['markComplete']
    out['metadataAvailable']=out['instrument'] is not None
    return out


def run(out, get=request):
    records=deliveries(get)
    results=[]
    for row in records:
        result=probe(row,get); results.append(result)
        print(row['symbol'], 'trade',result['tradeComplete'],'mark',result['markComplete'],'metadata',result['metadataAvailable'],flush=True)
    report={'version':'dated-data-audit-v14','source':BASE,'discovery':'delivery-price USDT; BTC/ETH/SOL USDT dated symbol pattern; not guaranteed complete universe','start':utc(START),'endExclusive':utc(END),'observedAt':utc(int(time.time()*1000)), 'settlements':len(records),'completeProbes':sum(x['probeComplete'] for x in results),'completeProbesWithMetadata':sum(x['probeComplete'] and x['metadataAvailable'] for x in results),'historicalRulesVerified':False,'approved':[],'contracts':results}
    out.parent.mkdir(parents=True,exist_ok=True); atomic(out,report)
    print('Saved',out,'settlements',len(records),'complete probes',report['completeProbes'],flush=True)
    return report


if __name__=='__main__':
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--out',type=Path,default=Path('backtests/futures-dated-data-v14.json'))
    run(parser.parse_args().out)
