"""v1.5: fixed weekly cash-and-carry on observed dated USDT contracts. Research only."""
import argparse, hashlib, json, math
from pathlib import Path
from collections import Counter
from dataclasses import dataclass
from dated_data_audit import request, PATTERN, DAY, BAR, START, END, BASE
from download_bybit_history import atomic, klines, ms, utc, checked_rows
from neutral_engine import load_spot, common_step
from download_neutral_spot import ROOT as SPOT_ROOT
from carver_engine import units

AUDIT=Path('backtests/futures-dated-data-v14.json')
ROOT=Path('backtests/bybit-dated-v15')
OUT=Path('backtests/futures-dated-carry-v15.json')
SYMBOLS=('BTC','ETH','SOL')
CAPITALS=(50.,500.)
FRACTIONS=(.75,.9)
THRESHOLDS=(0.,.003,.005,.01)
PERIODS=(('2025-observed',ms('2025-03-14T08:00:00Z'),ms('2026-01-01')),('2026-H1',ms('2026-01-01'),ms('2026-07-01')),('2026-H2',ms('2026-07-01'),END),('continuous',ms('2025-03-14T08:00:00Z'),END))
SPOT_HASHES={'BTC':'368e6d4deb619e0e5fbee4fb81b360e8ec6a1d21838e6bfd591d791304afaae6','ETH':'acf997cb9aa9c4453f6aa66e44e08993db3aa094a0885ac9c723275eedba13c0','SOL':'d611cb886d5a23ca4af6c1cdf1fe0ffbe7cc08838e1f27edd3fdc6480d3489d4'}
@dataclass(frozen=True)
class Cost:
    spot:float; futures:float; settle:float; slip:float; mm:float; guard:float
COSTS={'base':Cost(.001,.00055,.0005,.0005,.005,.10),'stress':Cost(.002,.0011,.001,.0015,.01,.10)}

def digest(path):return hashlib.sha256(path.read_bytes()).hexdigest()

def contract(row):
    s=row['symbol']; m=row['instrument']; e=int(row['deliveryTime']); p=float(row['deliveryPrice']); lot=m['lotSizeFilter']
    if not PATTERN.fullmatch(s) or s!=m['symbol'] or s.split('USDT')[0]!=m['baseCoin'] or m['contractType']!='LinearFutures' or m['settleCoin']!='USDT' or m['quoteCoin']!='USDT' or int(m['deliveryTime'])!=e or int(m['fundingInterval'])!=0 or not START<=e<END or e%BAR or int(m['launchTime'])>e-7*DAY or not math.isfinite(p) or p<=0:raise ValueError('Invalid dated contract '+s)
    step,minimum,notional,maximum=(float(lot[k]) for k in ('qtyStep','minOrderQty','minNotionalValue','maxMktOrderQty'))
    if not all(math.isfinite(x) and x>0 for x in (step,minimum,notional,maximum)) or maximum<minimum:raise ValueError('Invalid contract rules')
    return dict(symbol=s,asset=m['baseCoin'],expiry=e,settlement=p,step=step,minimum=minimum,notional=notional,maximum=maximum,start=e-7*DAY,metadata=m)

def catalog(path):
    d=json.loads(path.read_text());rows=d['contracts']; cs=[contract(r) for r in rows]
    if d['version']!='dated-data-audit-v14' or d['source']!=BASE or d['settlements']!=len(rows) or len(cs)!=len(set(c['symbol'] for c in cs)) or not cs:raise ValueError('Invalid audit catalog')
    if any(not r['probeComplete'] or not r['metadataAvailable'] for r in rows):raise ValueError('Incomplete audit catalog')
    # One contract per asset/expiry; do not retrospectively pick one of duplicates.
    if len(cs)!=len(set((c['asset'],c['expiry']) for c in cs)):raise ValueError('Ambiguous expiry')
    return sorted(cs,key=lambda c:(c['expiry'],c['symbol']))

def download(c,root=ROOT,get=request):
    folder=root/c['symbol'];folder.mkdir(parents=True,exist_ok=True);cache=folder/'pages';cache.mkdir(exist_ok=True)
    path=folder/'history.json'
    def query(endpoint,**params):
        r=get(endpoint,symbol=c['symbol'],**params)
        if r.get('symbol')!=c['symbol'] or r.get('category')!='linear':raise ValueError('Wrong dated response')
        return r
    if not path.exists():
        t=klines(cache,c['start'],c['expiry'],False,get=query);m=klines(cache,c['start'],c['expiry'],True,get=query)
        atomic(path,dict(version=1,source=BASE,contract=c,trade=t,mark=m))
    load(c,root)
    print(c['symbol'],'validated',flush=True)
    return path

def load(c,root=ROOT):
    path=root/c['symbol']/'history.json';d=json.loads(path.read_text())
    if d['version']!=1 or d['source']!=BASE or d['contract']!=c:raise ValueError('Dated cache provenance mismatch')
    return checked_rows(d['trade'],c['start'],c['expiry'],False),checked_rows(d['mark'],c['start'],c['expiry'],True),digest(path)

def settle_cash(cash,q,margin,entry,spot,delivery,cost):
    return cash+q*spot*(1-cost.slip)*(1-cost.spot)+margin+q*(entry-delivery)-q*delivery*cost.settle

def one(c,trade,mark,spot,spot_rules,cash,fraction,threshold,cost,prior_peak=None):
    # spot rows align to trade rows, with one extra open exactly at expiry.
    if len(spot)!=len(trade)+1 or len(mark)!=len(trade) or len(trade)<2 or any(int(t[0])!=int(s[0]) or int(t[0])!=int(m[0]) for t,s,m in zip(trade,spot,mark)) or int(spot[-1][0])!=c['expiry']:raise ValueError('Spot/dated alignment')
    before=float(cash);basis=trade[0][4]/spot[0][4]-1
    peak=max(before,prior_peak or before); r=dict(symbol=c['symbol'],expiry=c['expiry'],signalBasisPct=100*basis,initialUSDT=before,finalUSDT=before,quantity=0.,status='no-signal',fees=0.,slippage=0.,minEquity=before,peakEquity=peak,maxDrawdownPct=100*(1-before/peak) if peak>0 else 0.,liquidations=0)
    if basis<threshold or cash<=0:return r
    # First bar closes at the entry time. Entry at next open, no look-ahead.
    s,p=float(spot[1][1]),float(trade[1][1]);sb=s*(1+cost.slip);ps=p*(1-cost.slip)
    step=common_step(c['step'],spot_rules[0]);unit=sb*(1+cost.spot)+ps*(1+cost.futures)+p*(1+cost.slip)*max(cost.futures,cost.settle)
    q=units(min(cash*fraction/unit,c['maximum']),step)*step
    if q<=0 or q+1e-12<max(c['minimum'],spot_rules[2]) or q*sb<spot_rules[1] or q*ps<c['notional']:r['status']='minimum';return r
    # Only trade if previously closed candles show at least 100x order turnover.
    # Not a quote/depth guarantee; no current bar high/low/volume used for entry.
    if min(float(trade[0][6]),float(spot[0][6]))<100*q*max(s,p):r['status']='liquidity';return r
    margin=q*ps;fees=q*(sb*cost.spot+ps*cost.futures);cash-=q*sb+margin+fees
    if cash < -1e-8:raise AssertionError('Capital overallocated')
    r.update(quantity=q,status='open',fees=fees,slippage=q*(sb-s+p-ps),entryTime=int(trade[1][0]),entryBasisPct=100*(ps/sb-1))
    min_equity=before;dd=1-before/peak
    def equity(s,p):return cash+q*s*(1-cost.slip)*(1-cost.spot)+max(0.,margin+q*(ps-p*(1+cost.slip))-q*p*(1+cost.slip)*cost.futures)
    def sample(e):
        nonlocal peak,min_equity,dd
        peak=max(peak,e);min_equity=min(min_equity,e);dd=max(dd,1-e/peak)
    def risk(m):
        ratio=(margin+q*(ps-m))/(q*m)
        return 'liquidation' if ratio<=cost.mm+cost.futures else 'guard' if ratio<=cost.guard else None
    def exit_pair(s,p,status,t):
        nonlocal cash
        ss=s*(1-cost.slip);pb=p*(1+cost.slip);cash+=q*ss*(1-cost.spot);r['fees']+=q*ss*cost.spot;r['slippage']+=q*(s-ss)
        if status=='liquidation':r['liquidations']=1
        else:
            proceeds=margin+q*(ps-pb)-q*pb*cost.futures
            if proceeds<0:r['liquidations']=1;status='liquidation'
            cash+=max(0.,proceeds);r['fees']+=q*pb*cost.futures;r['slippage']+=q*(pb-p)
        r.update(status=status,exitTime=t);sample(cash)
    for k in range(1,len(trade)):
        t=int(trade[k][0]);so,sh,sl,sc=map(float,spot[k][1:5]);po,ph,pl,pc=map(float,trade[k][1:5]);mo,mh=map(float,mark[k][1:3]);sample(equity(so,po))
        status=risk(mo)
        if status:exit_pair(so,po,status,t);break
        # Conservative opposite extrema, not a simultaneous quote. If both risk levels touched, liquidation wins.
        sample(equity(sl,ph));status=risk(mh)
        if status:exit_pair(sl,ph,status,t);break
        sample(equity(sc,pc))
    else:
        so=float(spot[-1][1]);delivery=c['settlement'];status=risk(delivery)
        if status=='liquidation':exit_pair(so,delivery,status,c['expiry'])
        else:
            cash=settle_cash(cash,q,margin,ps,so,delivery,cost);r['fees']+=q*(so*(1-cost.slip)*cost.spot+delivery*cost.settle);r['slippage']+=q*so*cost.slip;r.update(status='settled',exitTime=c['expiry']);sample(cash)
    r.update(finalUSDT=float(cash),minEquity=float(min_equity),peakEquity=float(peak),maxDrawdownPct=100*dd)
    return r

def simulate(cs,spot,spot_rules,lo,hi,capital,fraction,threshold,cost):
    cash=capital;peak=capital;dd=0.;rows=[];start=int(spot[0][0]);last=lo
    for c,trade,mark in cs:
        if not lo<=c['start'] or not c['expiry']<hi:continue
        if c['start']<last:raise ValueError('Overlapping weekly cycles')
        last=c['expiry'];i=(c['start']-start)//BAR;j=(c['expiry']-start)//BAR
        if i<0 or j>=len(spot):raise ValueError('Missing spot history')
        r=one(c,trade,mark,spot[i:j+1],spot_rules,cash,fraction,threshold,cost,peak);cash=r['finalUSDT'];dd=max(dd,r['maxDrawdownPct']);peak=r['peakEquity'];rows.append(r)
    counts=Counter(r['status'] for r in rows);opened=sum(r['quantity']>0 for r in rows)
    return dict(finalUSDT=cash,returnPct=100*(cash/capital-1),maxDrawdownPct=dd,drawdownNote='sampled conservative opposite extrema, opens and closes',opens=opened,liquidations=sum(r['liquidations'] for r in rows),fees=sum(r['fees'] for r in rows),slippage=sum(r['slippage'] for r in rows),statusCounts=dict(counts),cycles=rows)

def run(audit=AUDIT,root=ROOT,spot_root=SPOT_ROOT,out=OUT,download_only=False):
    cs=catalog(audit)
    if download_only:
        for c in cs:download(c,root)
        return
    rows=[];hashes={};spothashes={}
    for asset in SYMBOLS:
        s,rules,h=load_spot(spot_root/(asset+'USDT')/'spot.json',asset+'USDT');spothashes[asset]=h
        if h!=SPOT_HASHES[asset]:raise ValueError('Frozen spot dataset hash mismatch '+asset)
        data=[]
        for c in cs:
            if c['asset']!=asset:continue
            t,m,h=load(c,root);hashes[c['symbol']]=h;data.append((c,t,m))
        for period,lo,hi in PERIODS:
            for cap in CAPITALS:
                for f in FRACTIONS:
                    for threshold in THRESHOLDS:
                        for case,cost in COSTS.items():rows.append(dict(asset=asset,period=period,initialUSDT=cap,fraction=f,threshold=threshold,case=case,**simulate(data,s,rules,lo,hi,cap,f,threshold,cost)))
            print(asset,period,'complete',flush=True)
    summary=[{k:v for k,v in row.items() if k!='cycles'} for row in rows];report=dict(version='dated-carry-v15',auditHash=digest(audit),spotHashes=spothashes,contractHashes=hashes,contracts=len(cs),totalRuns=len(rows),historicalRulesVerified=False,approved=[],summary=summary)
    out.parent.mkdir(parents=True,exist_ok=True);atomic(out,dict(**report,runs=rows));atomic(out.with_suffix('.summary.json'),report);print('Saved',out,len(rows),flush=True)

if __name__=='__main__':
    p=argparse.ArgumentParser(description=__doc__);p.add_argument('--download',action='store_true');p.add_argument('--audit',type=Path,default=AUDIT);p.add_argument('--root',type=Path,default=ROOT);p.add_argument('--spot',type=Path,default=SPOT_ROOT);p.add_argument('--out',type=Path,default=OUT);a=p.parse_args();run(a.audit,a.root,a.spot,a.out,a.download)
