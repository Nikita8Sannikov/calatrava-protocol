"""v0.9: offline, retrospective statistical selection of ALL v0.7/v0.8 trials."""
from __future__ import annotations
import argparse, hashlib, json, math
from pathlib import Path
import numpy as np
from futures_backtest import PERIODS, DAY, ms
from download_multi_history import SYMBOLS
from download_bybit_history import atomic
import multi_asset_engine as multi
import portfolio_engine as portfolio
import statistical_selection as stat

VERSION='futures-multi-statistical-v09'
CASES=('base','stress')
CAPITALS=(50.,500.)
PRIOR_TRIALS=452*2 # v0.6 nominal sensitivity, not independent observations
FIELDS=('finalUSDT','returnPct','maxDrawdownPct','opens','fills','liquidations')


def expected_keys():
    keys={('v07',(s,),'single',cap,cfg) for s in SYMBOLS for cap in CAPITALS for cfg in multi.configurations()}
    keys.update(('v08',b,m,cap,cfg) for b in portfolio.BASKETS for m in (('equal','inverse-vol-corr') if len(b)>1 else ('equal',)) for cap in CAPITALS for cfg in portfolio.configurations())
    return keys


def dates_for(p,periods=PERIODS):
    _,lo,hi=next(r for r in periods if r[0]==p)
    return np.arange(ms(lo)+DAY,ms(hi)+DAY,DAY,dtype=np.int64)


def good(r):return r['opens']>0 and r['liquidations']==0 and r['returnPct']>0

def primary(r):return good(r) and r['fills']>=20 and r['maxDrawdownPct']<=30


def collect(singles,joint,periods=PERIODS,expected=None):
    if expected is None:expected=expected_keys()
    names={p[0] for p in periods}; dates={p:dates_for(p,periods) for p in names}
    if set(singles)!=set(SYMBOLS) or joint.get('version')!=portfolio.VERSION or joint.get('complete') is not True:raise ValueError('Missing or incomplete reports')
    hashes=joint['inputHashes']
    if set(hashes)!=set(SYMBOLS) or any(not isinstance(h,str) or len(h)!=64 or any(c not in '0123456789abcdef' for c in h) for h in hashes.values()):raise ValueError('Invalid input hashes')
    index={}; refs={}; full={}; excluded={}
    for p in names:
        controls=joint['controls'][p]; seen=set()
        for z in controls:
            b=tuple(z['basket']);t=np.array([x[0] for x in z['priceHoldDailyMultiple']]);e=np.array([1.]+[x[1] for x in z['priceHoldDailyMultiple']],float)
            if b in seen or not np.array_equal(t,dates[p]) or not np.isfinite(e).all() or np.any(e<=0):raise ValueError('Invalid benchmark dates or values')
            seen.add(b);refs[(b,p)]=np.diff(np.log(e))
            if len(b)==1:
                old=singles[b[0]]['controls'][p]['perpetualPriceReturnPctNoCosts']
                if not math.isclose(100*(e[-1]-1),old,abs_tol=1e-7):raise ValueError('Single-market benchmark mismatch')
        if seen!=set(portfolio.BASKETS):raise ValueError('Missing basket benchmark')
    sources=[]
    for s,d in singles.items():
        if d.get('version')!=multi.VERSION or d.get('symbol')!=s or d.get('input_sha256')!=hashes[s]:raise ValueError('Single-market dataset mismatch')
        sources.append(('v07',s,d))
    sources.append(('v08',None,joint))
    for version,s,d in sources:
        if set(d['periods'])!=names:raise ValueError('Wrong period matrix')
        for p,rows in d['periods'].items():
            for r in rows:
                k=(version,(s,) if s else tuple(r['basket']),'single' if s else r['allocation'],float(r['initialUSDT']),tuple(r['config']));c=r['case']; ix=(k,p,c)
                if k not in expected or c not in CASES or ix in index:raise ValueError('Unexpected or duplicate run')
                if not all(math.isfinite(r[f]) for f in FIELDS) or not math.isclose(r['returnPct'],100*(r['finalUSDT']/k[3]-1),abs_tol=1e-7):raise ValueError('Invalid result metrics')
                if any(r[f]<0 or int(r[f])!=r[f] for f in ('opens','fills','liquidations')):raise ValueError('Invalid execution counts')
                t=np.asarray([x[0] for x in r['dailyEquity']]);
                if not np.array_equal(t,dates[p]):raise ValueError('Daily dates mismatch')
                if not math.isclose(r['dailyEquity'][-1][1],r['finalUSDT'],rel_tol=1e-9,abs_tol=1e-8):raise ValueError('Final equity mismatch')
                index[ix]={f:r[f] for f in FIELDS}
                if p=='continuous':
                    try:_,e,ret=stat.daily(r)
                    except ValueError as exc:
                        if str(exc) not in ('Bad equity','Equity after bankruptcy'):raise
                        excluded[k]=str(exc);continue
                    full[(k,c)]=(e,ret)
    if set(index)!={(k,p,c) for k in expected for p in names for c in CASES}:raise ValueError('Incomplete trial matrix')
    if joint['totalRuns']!=sum(k[0]=='v08' for k,p,c in index):raise ValueError('Wrong v0.8 total')
    return index,full,refs,dates['continuous'],excluded


def build(singles,joint,reps=2000,periods=PERIODS,expected=None):
    index,full,refs,times,excluded=collect(singles,joint,periods,expected)
    allkeys=sorted({k for k,p,c in index}); names=[p[0] for p in periods]; resets=[p for p in names if p!='continuous']; candidates=[];groups=[]
    for cap in CAPITALS:
        original=[k for k in allkeys if k[3]==cap];kk=[k for k in original if k not in excluded]
        if not kk:continue
        if len(kk)<2:raise ValueError('At least two valid paths required for DSR dispersion')
        mats=[np.column_stack([full[k,c][1] for k in kk]) for c in CASES]
        # Same candidate universe for both cost assumptions. Keep inactive and losing paths.
        group=dict(initialUSDT=cap,nominalConfigs=len(original),validConfigs=len(kk),cases={},walkForward=stat.walkforward(kk,mats,times,index))
        rr=[dict(config=k,cases={},resetPeriods={p:{c:index[k,p,c] for c in CASES} for p in resets}) for k in kk]
        # Simultaneous lower bounds across BOTH cases and both benchmarks within capital.
        valid=[(i,c) for i,k in enumerate(kk) for c in CASES if np.all(full[k,c][0]>0)]
        boot={(i,c):{'cash':[],'basketPriceNoCosts':[]} for i,c in valid}
        columns=[]; tags=[]
        for i,c in valid:
            log=np.log1p(full[kk[i],c][1]);columns.extend([log,log-refs[(kk[i][1],'continuous')]])
            tags.extend([(i,c,'cash'),(i,c,'basketPriceNoCosts')])
        if columns:
            x=np.column_stack(columns)
            for L in (10,20,60):
                for (i,c,b),z in zip(tags,stat.bootstrap(x,L,reps)):
                    boot[i,c][b].append(z)
        for c,m in zip(CASES,mats):
            ss=stat.sharpe(m); distinct=stat.unique_columns(m); active=np.array([index[k,'continuous',c]['opens']>0 for k in kk]);ad=stat.unique_columns(m[:,active]) if active.any() else m[:,:0]
            n=2*len(original);h=stat.hurdle(ss,n);hp=stat.hurdle(ss,n+PRIOR_TRIALS)
            group['cases'][c]=dict(active=int(active.sum()),uniquePaths=distinct.shape[1],assumedTrials=n,priorSensitivityTrials=n+PRIOR_TRIALS,dailyHurdle=h,priorSensitivityHurdle=hp,pboAll=stat.pbo(m),pboDistinct=stat.pbo(distinct),pboActiveDistinct=stat.pbo(ad))
            for i,k in enumerate(kk):
                rr[i]['cases'][c]=dict(**index[k,'continuous',c],annualSharpe=float(ss[i]*math.sqrt(365)) if m[:,i].std()>1e-14 else None,dsr=stat.dsr(m[:,i],h),dsrPriorSensitivity=stat.dsr(m[:,i],hp),bootstrap=boot.get((i,c)))
        for k,r in zip(kk,rr):
            z=list(r['cases'].values());fail=[]
            if not all(primary(x) for x in z):fail.append('primary')
            if not all(good(index[k,p,c]) for p in resets for c in CASES):fail.append('allPeriods')
            if not all(x['dsr'] is not None and x['dsr']>=.95 for x in z):fail.append('dsr')
            if not all(x['bootstrap'] and all(q['simultaneousLower95Pct']>0 for a in x['bootstrap'].values() for q in a) for x in z):fail.append('bootstrap')
            r.update(screenFailures=fail,passesRetrospectiveScreen=not fail,passesPriorSensitivity=all(x['dsrPriorSensitivity'] is not None and x['dsrPriorSensitivity']>=.95 for x in z))
        candidates.extend(rr);groups.append(group)
    for k,reason in sorted(excluded.items()):candidates.append(dict(config=k,screenFailures=['invalidDailyEquity'],passesRetrospectiveScreen=False,reason=reason,cases={c:index[k,'continuous',c] for c in CASES}))
    passed=[r['config'] for r in candidates if r['passesRetrospectiveScreen']]
    # v0.7/v0.8 identical equity paths are not independent confirmations.
    duplicates=[]; seen={}
    for k in sorted({k for k,c in full if k not in excluded}):
        a=np.round(np.column_stack([full[k,c][1] for c in CASES]),12).astype('<f8');a[a==0]=0. # normalize negative zero
        sig=(k[3],hashlib.sha256(a.tobytes()).hexdigest());seen.setdefault(sig,[]).append(k)
    duplicates=[v for v in seen.values() if len(v)>1]
    return dict(version=VERSION,complete=True,inputHashes=joint['inputHashes'],configs=len(allkeys),historicalRuns=len(index),bootstrapReps=reps,groups=groups,candidates=candidates,duplicateContinuousPathGroups=duplicates,retrospectivePasses=passed,prospectiveApproved=[],limitations=['All history is already observed; no pristine holdout. No real or demo execution approval.','The v0.7 and v0.8 engines differ in execution and risk bookkeeping; repeated configurations are retained and duplicate daily return paths flagged, not treated as independent evidence.','Nominal DSR count includes both scenarios and all current trials at each capital; prior sensitivity adds 904 nominal v0.6 trials using current cross-trial dispersion, not a full global DSR. DSR assumes independent observations.','PBO ranks flat curves at zero; distinct and active-only diagnostics are not prospective evidence.','Circular bootstrap uses shared dates, simultaneous lower bounds across all log-valid configs, cases and both references per capital/block length. Nonstationarity remains. Bankrupt paths cannot qualify.','Walk-forward ranks past continuous curves and evaluates independent reset runs, not an executable switching strategy.','Price proxies use fixed equal-weight starting quantities and omit costs/funding. Data hashes are cross-checked between reports, not re-read from raw candles. Historical exchange rules remain unverified.'])


def main():
    p=argparse.ArgumentParser(description=__doc__);p.add_argument('--dir',type=Path,default=Path('backtests'));p.add_argument('--out',type=Path,default=Path('backtests/futures-multi-statistical-v09.json'));a=p.parse_args()
    paths={s:a.dir/'futures-multi-v07'/f'{s}.json' for s in SYMBOLS};paths['portfolio']=a.dir/'futures-portfolio-v08.json';docs={};digests={}
    for k,path in paths.items():
        raw=path.read_bytes();digests[k]=hashlib.sha256(raw).hexdigest();docs[k]=json.loads(raw)
    report=build({s:docs[s] for s in SYMBOLS},docs['portfolio']);report['sourceReportHashes']=digests
    a.out.parent.mkdir(parents=True,exist_ok=True);atomic(a.out,report)
    for g in report['groups']:
        print('Capital',g['initialUSDT'],'nominal',g['nominalConfigs'],'valid',g['validConfigs'],flush=True)
        for c,x in g['cases'].items():print(c,'PBO distinct',x['pboDistinct'],'unique paths',x['uniquePaths'],flush=True)
        for w in g['walkForward']:print('WF',w,flush=True)
    eligible=[r for r in report['candidates'] if not any(f in r['screenFailures'] for f in ('primary','allPeriods','invalidDailyEquity'))]
    print('Primary + all periods:',len(eligible),flush=True)
    for r in eligible:print(r['config'],[(c,round(z['finalUSDT'],2),z['dsr'],z['bootstrap']['cash'][1]['simultaneousLower95Pct'] if z['bootstrap'] else None) for c,z in r['cases'].items()],r['screenFailures'],flush=True)
    print('Retrospective passes:',len(report['retrospectivePasses']),'Prospective approved: 0',flush=True);print('Saved',a.out,flush=True)

if __name__=='__main__':main()
