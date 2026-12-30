"""Prospectively registered ETH Turtle shadow replay. Public data only, no orders."""
from __future__ import annotations
import argparse, hashlib, json, time, fcntl
from pathlib import Path
import numpy as np
from download_bybit_history import BAR, atomic, klines, request, utc
from download_multi_history import END, START, dataset_path, funding_for
from multi_asset_engine import load_asset, turtle_tick
from futures_historical import validate_bars, validate_funding
from futures_backtest import DAY
import turtle_engine as turtle

ROOT=Path('backtests/futures-shadow-v10'); SYMBOL='ETHUSDT'
SYSTEMS=('s1-filtered','s1-unfiltered'); CAPITAL=50.; RISK=.02
LOCK=Path(__file__).with_name('selection-lock-v0.9.json')
DEPS=('shadow_arena.py','turtle_engine.py','carver_engine.py','futures_historical.py','futures_backtest.py','multi_asset_engine.py','download_bybit_history.py','download_multi_history.py')
def digest(p):return hashlib.sha256(p.read_bytes()).hexdigest()
def code_hashes():return {p:digest(Path(__file__).with_name(p)) for p in DEPS}
def register(path,now,history_hash,hashes):
    if path.exists():raise ValueError('Already registered; never reset an experiment')
    s=dict(version='futures-shadow-v10',registeredAt=now,start=(now//DAY+1)*DAY,historyHash=history_hash,codeHashes=hashes,systems=list(SYSTEMS),initialUSDT=CAPITAL,riskPerN=RISK,maxUnits=1,mode='long-short',realTrading=False,approved=False,lastObservedEnd=None,observations=[])
    atomic(path,s);return s

def replay(trade,mark,fund,tick,costs,start,end):
    first=int(trade[0,0]);i,j=(start-first)//BAR,(end-first)//BAR
    if start%DAY or end%DAY or not 0<=i<j<len(trade):raise ValueError('Missing complete day or terminal bar')
    levels=turtle.daily_levels(trade[:j]);rows=[(int(trade[k,0]),*map(float,trade[k,1:5]),*map(float,mark[k,1:5]),fund.get(int(trade[k,0]))) for k in range(j)]
    out={};terminal=(float(trade[j,1]),float(mark[j,1]))
    with turtle_tick(tick):
        winners=turtle.shadow_winners(rows,levels)
        for system in SYSTEMS:
            out[system]={case:turtle.simulate(rows[i:j],terminal,levels,winners,system,'long-short',RISK,1,cost,case,CAPITAL) for case,cost in costs.items()}
    return out,dict(cash=CAPITAL,ethPriceNoCosts=CAPITAL*terminal[0]/rows[i][1])

def run(root=ROOT,now=None,get=request):
    root.mkdir(parents=True,exist_ok=True);now=int(time.time()*1000) if now is None else now
    with (root/'run.lock').open('a') as guard:
        fcntl.flock(guard,fcntl.LOCK_EX|fcntl.LOCK_NB)
        path=root/'state.json';hist=dataset_path(SYMBOL);lock=json.loads(LOCK.read_text());rawhash=digest(hist)
        if lock['status']!='no_candidates_qualified' or lock['inputHashes'][SYMBOL]!=rawhash:raise ValueError('Frozen v0.9 history mismatch')
        hashes=code_hashes()
        if not path.exists():
            s=register(path,now,rawhash,hashes);print('REGISTERED',utc(s['start']),'UTC; research only, no orders');return s
        s=json.loads(path.read_text())
        if s['start']!=(s['registeredAt']//DAY+1)*DAY or s['historyHash']!=rawhash or s['codeHashes']!=hashes or s['systems']!=list(SYSTEMS) or s['initialUSDT']!=CAPITAL or s['riskPerN']!=RISK or s['maxUnits']!=1 or s['mode']!='long-short' or s['approved'] or s['realTrading']:raise ValueError('Frozen configuration changed')
        # Require terminal opening price from a fully closed bar, plus 1 minute publication buffer.
        end=((now-60000-BAR)//DAY)*DAY
        if end<=s['start'] or (s['lastObservedEnd'] is not None and end<=s['lastObservedEnd']):print('No new complete UTC research day');return s
        trade,mark,fund,_,rules,tick,costs=load_asset(hist,SYMBOL)
        extension=root/s.get('extensionFile','extension-uninitialized.json');cache=root/'pages';cache.mkdir(exist_ok=True)
        old=json.loads(extension.read_text()) if extension.exists() else dict(end=END,trade=[],mark=[],funding=[])
        if s.get('extensionHash') and (not extension.exists() or digest(extension)!=s['extensionHash']):raise ValueError('Extension differs from registered state; inspect before resuming')
        lo=old['end'];hi=end+BAR
        if lo>hi or lo<END or (s['lastObservedEnd'] is not None and lo!=s['lastObservedEnd']+BAR):raise ValueError('Invalid extension boundary')
        def query(endpoint,**params):
            r=get(endpoint,symbol=SYMBOL,**params)
            if endpoint in ('/v5/market/kline','/v5/market/mark-price-kline') and (r.get('symbol')!=SYMBOL or r.get('category')!='linear'):raise ValueError('Wrong market')
            return r
        if hi>lo:
            old['trade']+=klines(cache,lo,hi,False,get=query);old['mark']+=klines(cache,lo,hi,True,get=query)
            old['funding']+=funding_for(SYMBOL,cache,lo,hi,query);old['end']=hi
        extra=validate_bars(old['trade'],END,hi,7);extra_mark=validate_bars(old['mark'],END,hi,5)
        funding=validate_funding(sorted([*fund.items(),*old['funding']],key=lambda x:x[0]),START,hi)
        result,controls=replay(np.concatenate([trade,extra]),np.concatenate([mark,extra_mark]),funding,tick,costs,s['start'],end)
        # Publish an immutable extension generation first, then atomic state pointer.
        generation=root/f'extension-{hi}.json';atomic(generation,old)
        s['extensionFile']=generation.name;s['extensionHash']=digest(generation)
        previous=s['lastObservedEnd'] or s['start'];s['lastObservedEnd']=end
        s['observations'].append(dict(observedAt=now,endExclusive=end,daysSincePrior=(end-previous)//DAY,results={k:{c:{x:v for x,v in r.items() if x!='dailyEquity'} for c,r in z.items()} for k,z in result.items()},controls=controls))
        s['latest']=result;atomic(path,s)
        print('SHADOW',utc(end),controls,[(k,c,round(r['finalUSDT'],2),r['liquidations']) for k,z in result.items() for c,r in z.items()]);return s

if __name__=='__main__':
    p=argparse.ArgumentParser(description=__doc__);p.add_argument('--out',type=Path,default=ROOT);a=p.parse_args();run(a.out)
