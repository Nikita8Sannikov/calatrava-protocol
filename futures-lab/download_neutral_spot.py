"""Public Bybit spot candles, aligned with v0.7 perpetual history."""
from pathlib import Path
import argparse, hashlib, time
from download_bybit_history import request,klines,atomic,utc,BASE
from download_multi_history import START,END,SYMBOLS
ROOT=Path('backtests/bybit-neutral-v10')
def download(symbol,root=ROOT,get=request):
    folder=root/symbol;folder.mkdir(parents=True,exist_ok=True);cache=folder/'pages';cache.mkdir(exist_ok=True)
    def query(endpoint,**params):
        r=get(endpoint,category='spot',symbol=symbol,**params)
        if endpoint=='/v5/market/kline' and (r.get('symbol')!=symbol or r.get('category')!='spot'):raise ValueError('Wrong spot response')
        return r
    rules=query('/v5/market/instruments-info')['list']
    if len(rules)!=1 or rules[0]['symbol']!=symbol or rules[0]['quoteCoin']!='USDT' or rules[0]['status']!='Trading':raise ValueError('Invalid spot instrument')
    trade=klines(cache,START,END,False,get=query)
    path=folder/'spot.json';atomic(path,dict(version=1,source=BASE,category='spot',symbol=symbol,start=START,endExclusive=END,trade=trade,rules=rules[0],observedAt=utc(int(time.time()*1000)),historicalRulesVerified=False))
    print(symbol,'spot',len(trade),'SHA256',hashlib.sha256(path.read_bytes()).hexdigest());return path
if __name__=='__main__':
    p=argparse.ArgumentParser(description=__doc__);p.add_argument('--out',type=Path,default=ROOT);p.add_argument('--symbols',nargs='+',choices=SYMBOLS,default=list(SYMBOLS));a=p.parse_args()
    for s in dict.fromkeys(a.symbols):download(s,a.out)
