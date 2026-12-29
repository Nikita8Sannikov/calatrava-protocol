"""Download ETHUSDT/SOLUSDT public Bybit linear history; reuse existing BTC dataset."""
from __future__ import annotations
import argparse, hashlib, json, math, time
from pathlib import Path
from download_bybit_history import BAR, HOUR, BASE, atomic, klines, request, ms, utc
from futures_historical import validate_funding

SYMBOLS=('BTCUSDT','ETHUSDT','SOLUSDT')
START=ms('2023-01-01'); END=ms('2026-12-24T00:15:00Z')
ROOT=Path('backtests/bybit-multi-v07')
BTC=Path('backtests/bybit-futures-v02/bybit-linear-btcusdt.json')


def dataset_path(symbol,root=ROOT,btc=BTC):
    if symbol not in SYMBOLS: raise ValueError('Unsupported symbol')
    return btc if symbol=='BTCUSDT' else root/symbol/f'bybit-linear-{symbol.lower()}.json'


def funding_for(symbol,cache,start,end,get):
    cursor=end-1; events={}
    while cursor>=start:
        path=cache/f'funding-before-{cursor}.json'
        raw=json.loads(path.read_text()) if path.exists() else get('/v5/market/funding/history',endTime=cursor,limit=200)['list']
        if not raw: raise ValueError(f'{symbol}: funding history exhausted')
        page={}
        for r in raw:
            t=int(r['fundingRateTimestamp']); rate=float(r['fundingRate'])
            if r.get('symbol')!=symbol or t>cursor or t in page or t%BAR or not math.isfinite(rate):raise ValueError('Invalid funding page')
            page[t]=rate
        if not path.exists():atomic(path,raw)
        for t,v in page.items():
            if start<=t<end:
                if t in events:raise ValueError('Duplicate funding event')
                events[t]=v
        cursor=min(page)-1
    result=sorted(events.items()); validate_funding(result,start,end)
    return result


def download(symbol,root=ROOT,*,start=START,end=END,get=request):
    if symbol not in SYMBOLS[1:]:raise ValueError('Use existing BTC history; ETH/SOL only')
    if start>=end or start%BAR or end%BAR or end>int(time.time()*1000)//BAR*BAR:raise ValueError('Unaligned or future history')
    path=dataset_path(symbol,root); path.parent.mkdir(parents=True,exist_ok=True)
    cache=path.parent/'pages';cache.mkdir(exist_ok=True)
    def query(endpoint,**params):
        r=get(endpoint,symbol=symbol,**params)
        if endpoint in ('/v5/market/kline','/v5/market/mark-price-kline') and (r.get('symbol')!=symbol or r.get('category')!='linear'):
            raise ValueError('Candle response symbol/category mismatch')
        return r
    instruments=query('/v5/market/instruments-info')['list']
    if len(instruments)!=1:raise ValueError('Expected one instrument')
    instrument=instruments[0]
    if instrument.get('symbol')!=symbol or instrument.get('contractType')!='LinearPerpetual' or instrument.get('settleCoin')!='USDT' or instrument.get('status')!='Trading':raise ValueError('Expected active USDT linear perpetual')
    if int(instrument['launchTime'])>start:raise ValueError('Instrument launched after requested start; do not shorten common window')
    risk=[];cursor=None;seen=set()
    while True:
        r=query('/v5/market/risk-limit',**({'cursor':cursor} if cursor else {}));risk.extend(x for x in r['list'] if x.get('symbol')==symbol)
        cursor=r.get('nextPageCursor')
        if not cursor:break
        if cursor in seen:raise ValueError('Risk cursor loop')
        seen.add(cursor)
    if not risk:raise ValueError('Missing risk tiers')
    print(symbol,'lot',instrument['lotSizeFilter'],'tick',instrument['priceFilter']['tickSize'],flush=True)
    trade=klines(cache,start,end,False,get=query);mark=klines(cache,start,end,True,get=query)
    events=funding_for(symbol,cache,start,end,query)
    rules={'observedAt':utc(int(time.time()*1000)),'instrument':instrument,'riskTiers':risk,'historicalRulesVerified':False}
    d={'version':1,'source':BASE,'category':'linear','symbol':symbol,'start':start,'endExclusive':end,'intervalMs':BAR,'trade':trade,'mark':mark,'funding':events,'fundingGapsOver8h':[],'rulesSnapshot':rules}
    atomic(path,d)
    manifest={'symbol':symbol,'file':str(path),'sha256':hashlib.sha256(path.read_bytes()).hexdigest(),'tradeBars':len(trade),'markBars':len(mark),'fundingEvents':len(events),'start':utc(start),'endExclusive':utc(end),'rulesSnapshot':rules}
    atomic(path.parent/'manifest.json',manifest);print(json.dumps({k:v for k,v in manifest.items() if k!='rulesSnapshot'},indent=2),flush=True)
    return path

if __name__=='__main__':
    p=argparse.ArgumentParser(description=__doc__);p.add_argument('--symbols',nargs='+',choices=SYMBOLS[1:],default=list(SYMBOLS[1:]));p.add_argument('--out',type=Path,default=ROOT);a=p.parse_args()
    for s in dict.fromkeys(a.symbols):download(s,a.out)
