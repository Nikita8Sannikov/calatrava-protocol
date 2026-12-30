"""v1.2: offline relative-value pairs research, not a cointegration claim or live trader."""
from __future__ import annotations
import argparse,itertools,json,math
from pathlib import Path
import numpy as np
from futures_backtest import BAR,DAY,PERIODS,ms
from futures_historical import SURCHARGE
from carver_engine import units
from portfolio_engine import Wallet
from multi_asset_engine import load_asset
from download_multi_history import SYMBOLS,dataset_path
from download_bybit_history import atomic

VERSION='futures-pairs-v12'
OUT=Path('backtests/futures-pairs-v12.json')
LOCK=Path(__file__).with_name('selection-lock-v0.9.json')
PAIRS=tuple(itertools.combinations(SYMBOLS,2))
WINDOWS=(30,90); ENTRY=(2.,2.5); GROSS=(.75,1.5); CAPITALS=(50.,500.)
LEVERAGE=2; MAX_IMBALANCE=.20; STOP_Z=4.; MAX_DAYS=30

def features(x,y,window):
    if len(x)!=len(y) or not np.array_equal(x[:,0],y[:,0]):raise ValueError('Unaligned pair')
    if int(x[0,0])%DAY:raise ValueError('Non-UTC start')
    # Completed day closes. Reference distribution excludes latest observation.
    ratio=np.log(x[95::96,4])-np.log(y[95::96,4]); first=int(x[0,0]);out={}
    for i in range(window,len(ratio)):
        ref=ratio[i-window:i];sd=float(np.std(ref,ddof=1));z=float((ratio[i]-np.mean(ref))/sd) if sd>1e-12 else None
        out[first+(i+1)*DAY]=z
    return out

def quantities(w,p,side,gross):
    if any(a.side for a in w.a.values()):raise ValueError('Pair already open')
    target=w.cash*gross/2; plan={};total=0.;notionals=[]
    for s,d in side.items():
        a=w.a[s];f=p[s]*(1+d*a.c.slip);q=units(target/f,a.c.qty_step)*a.c.qty_step;n=q*f
        if q<=0 or n+1e-8<a.c.min_notional:return None
        total+=n*(1/LEVERAGE+2*a.c.fee*(1+a.c.slip));notionals.append(q*p[s]);plan[s]=q
    if total>w.cash+1e-9 or abs(notionals[0]-notionals[1])/max(notionals)>MAX_IMBALANCE:return None
    return plan

def open_pair(w,p,side,gross):
    plan=quantities(w,p,side,gross)
    if plan is None:return False
    # Atomic in simulation only. Both legs preflighted; live legging not modeled.
    for s,q in plan.items():
        if not w.add(s,side[s],q,p[s]) or abs(w.a[s].qty-q)>1e-9:raise AssertionError('Pair preflight mismatch')
    return True

def close_pair(w,p):
    for s,a in w.a.items():
        if a.side:w.call(s,'reduce',a.qty,p[s])

def liquidation(w,marks,exit_prices):
    hits=sum(a.liquidation(marks[s]) for s,a in w.a.items())
    if hits:close_pair(w,exit_prices)
    return hits

def settle(w,marks,rates,case):
    surcharge=SURCHARGE if case=='stress' else 0.
    # Conservative same-timestamp sequencing: debits before credits.
    due=[s for s,a in w.a.items() if a.side and rates[s] is not None]
    due.sort(key=lambda s:-(w.a[s].side*rates[s]+surcharge))
    for s in due:w.call(s,'historical_fund',marks[s],rates[s],surcharge)

def simulate(markets,pair,lo,hi,zs,entry,gross,capital,case):
    x,y=pair;first=markets[x]['first'];i,j=(lo-first)//BAR,(hi-first)//BAR
    if lo%DAY or hi%DAY or not 0<=i<j<len(markets[x]['rows']) or j>=len(markets[y]['rows']):raise ValueError('Invalid period')
    if any(t not in zs for t in range(lo,hi,DAY)):raise ValueError('Missing feature warmup')
    w=Wallet({s:markets[s]['costs'][case] for s in pair},capital,LEVERAGE)
    direction=0;opened=None;blocked=False;entries=exits=skips=stops=held=0;maximb=0.;daily=[]
    for k in range(i,j):
        r={s:markets[s]['rows'][k] for s in pair};t=r[x][0];op={s:r[s][1] for s in pair};cl={s:r[s][4] for s in pair};mo={s:r[s][5] for s in pair}
        if direction:
            hit=liquidation(w,mo,op)
            if not hit:
                settle(w,mo,{s:r[s][9] for s in pair},case);hit=liquidation(w,mo,op)
            if hit:direction=0;blocked=True
        w.mark(op)
        if t%DAY==0:
            z=zs[t]
            if z is not None and abs(z)<=.5:blocked=False
            if direction:
                # direction +1 = long first asset / short second, entered negative z.
                stop=z is None or direction*z<=-STOP_Z or t-opened>=MAX_DAYS*DAY
                if stop or direction*z>=0:
                    close_pair(w,op);direction=0;exits+=1
                    if stop:stops+=1;blocked=True
            elif not blocked and z is not None and entry<=abs(z)<STOP_Z:
                d=1 if z<0 else -1
                if open_pair(w,op,{x:d,y:-d},gross):
                    direction=d;opened=t;entries+=1
                    ns=[w.a[s].qty*op[s] for s in pair];maximb=max(maximb,abs(ns[0]-ns[1])/max(ns))
                    if liquidation(w,mo,op):direction=0;blocked=True
                else:skips+=1
            w.mark(op)
        if direction:
            held+=1
            bad={s:r[s][3 if w.a[s].side==1 else 2] for s in pair}
            badmark={s:r[s][7 if w.a[s].side==1 else 6] for s in pair}
            # Different markets' extrema need not coincide: conservative bound.
            w.mark(bad,True)
            if liquidation(w,badmark,bad):direction=0;blocked=True;w.mark(bad,True)
        w.mark(cl)
        if (t+BAR)%DAY==0:daily.append([t+BAR,float(w.net(cl))])
    p={s:markets[s]['rows'][j][1] for s in pair};m={s:markets[s]['rows'][j][5] for s in pair};liquidation(w,m,p);final=float(w.mark(p));daily[-1][1]=final
    return dict(finalUSDT=final,returnPct=100*(final/capital-1),maxDrawdownPct=100*w.dd,opens=entries,closes=exits,stopExits=stops,skippedEntries=skips,liquidations=sum(a.liquidations for a in w.a.values()),fills=sum(a.opens+a.closes for a in w.a.values()),feesPaid=sum(a.fees for a in w.a.values()),slippageUSDT=sum(a.slippage for a in w.a.values()),fundingNetPaid=sum(a.funding for a in w.a.values()),maxEntryImbalancePct=100*maximb,heldBars=held,dailyEquity=daily,endSides={s:a.side for s,a in w.a.items()})

def good(r):return r['opens']>0 and r['liquidations']==0 and r['returnPct']>0

def run(out=OUT,periods=PERIODS,expected=None):
    expected=json.loads(LOCK.read_text())['inputHashes'] if expected is None else expected
    markets={};trades={};hashes={}
    for s in SYMBOLS:
        tr,ma,fu,h,_,_,costs=load_asset(dataset_path(s),s)
        if h!=expected[s]:raise ValueError(f'{s}: frozen dataset mismatch')
        hashes[s]=h;trades[s]=tr;markets[s]=dict(first=int(tr[0,0]),costs=costs,rows=[(int(t),*map(float,a[1:5]),*map(float,b[1:5]),fu.get(int(t))) for a,b in zip(tr,ma) for t in [a[0]]])
    rr=[];summary=[]
    for pair in PAIRS:
        zs={n:features(trades[pair[0]],trades[pair[1]],n) for n in WINDOWS}
        index={}
        for name,lo,hi in periods:
            for cap,n,e,g,case in itertools.product(CAPITALS,WINDOWS,ENTRY,GROSS,('base','stress')):
                r=dict(pair=list(pair),period=name,initialUSDT=cap,window=n,entryZ=e,gross=g,case=case,**simulate(markets,pair,ms(lo),ms(hi),zs[n],e,g,cap,case));rr.append(r);index[name,cap,n,e,g,case]=r
            print('/'.join(pair),name,'complete',flush=True)
        for cap,n,e,g in itertools.product(CAPITALS,WINDOWS,ENTRY,GROSS):
            a=[index['continuous',cap,n,e,g,c] for c in ('base','stress')];allgood=all(good(index[p,cap,n,e,g,c]) for p,_,_ in periods for c in ('base','stress'))
            summary.append(dict(pair=list(pair),initialUSDT=cap,window=n,entryZ=e,gross=g,allPeriodsBoth=allgood,continuous=[{k:v for k,v in r.items() if k!='dailyEquity'} for r in a]))
    meta=dict(version=VERSION,inputHashes=hashes,totalRuns=len(rr),historicalRulesVerified=False,approved=[],leverage=LEVERAGE,maxEntryImbalance=MAX_IMBALANCE,summary=summary)
    out.parent.mkdir(parents=True,exist_ok=True);atomic(out,dict(**meta,runs=rr));atomic(out.with_suffix('.summary.json'),meta);print('Saved',out,len(rr),flush=True);return meta

if __name__=='__main__':
    p=argparse.ArgumentParser(description=__doc__);p.add_argument('--out',type=Path,default=OUT);a=p.parse_args();run(a.out)
