"""v1.3: retrospective cash-relative audit of all v1.2 configurations; no trade approval."""
from __future__ import annotations
import argparse, hashlib, itertools, json, math
from pathlib import Path
import numpy as np
import pairs_engine as pe
import statistical_selection as st
from futures_backtest import PERIODS, DAY, ms
from download_bybit_history import atomic

SOURCE=Path('backtests/futures-pairs-v12.json')
OUT=Path('backtests/futures-pairs-audit-v13.json')
CASES=('base','stress')
EXPECTED={'BTCUSDT':'a8fc668e67be5323c9b679227f0c3afd6fffc08a7b6901e99b8a00074e2046f3','ETHUSDT':'771077eb2712df05e45e084822bbf9d7b27ec3ce2f63cb25ecbb6332b7c6788c','SOLUSDT':'805e0071b4a4409aff87c2d7250c80ba7e3eee7f1ef867e7d18c594210d5d488'}

def key(r):return (tuple(r['pair']),r['initialUSDT'],r['window'],r['entryZ'],r['gross'])
def matrix():return set(itertools.product(pe.PAIRS,pe.CAPITALS,pe.WINDOWS,pe.ENTRY,pe.GROSS))
def primary(r):return pe.good(r) and r['fills']>=20 and r['maxDrawdownPct']<=30

def build(doc, summary, reps=2000):
    if doc.get('version')!=pe.VERSION or doc.get('inputHashes')!=EXPECTED:raise ValueError('Wrong source or data hashes')
    if {k:v for k,v in doc.items() if k!='runs'}!=summary:raise ValueError('Summary differs from full report')
    expected=matrix(); periods={p:(ms(lo),ms(hi)) for p,lo,hi in PERIODS}; idx={}; curves={}
    if doc['totalRuns']!=len(doc['runs']) or len(doc['runs'])!=len(expected)*len(periods)*2:raise ValueError('Incomplete matrix')
    for r in doc['runs']:
        k=key(r); p=r['period'];c=r['case']; tag=(k,p,c)
        if k not in expected or p not in periods or c not in CASES or tag in idx:raise ValueError('Invalid/duplicate configuration')
        t,e,ret=st.daily(r);lo,hi=periods[p]
        if not np.array_equal(t,np.arange(lo+DAY,hi+DAY,DAY)):raise ValueError('Unexpected dates')
        if not math.isclose(r['returnPct'],100*(r['finalUSDT']/k[1]-1),abs_tol=1e-8):raise ValueError('Return mismatch')
        idx[tag]=r;curves[tag]=(t,e,ret)
    ss={key(r):r for r in summary['summary']}
    if len(summary['summary'])!=len(expected) or set(ss)!=expected:raise ValueError('Incomplete summary')
    for k,s in ss.items():
        if s['continuous']!=[{a:b for a,b in idx[k,'continuous',c].items() if a!='dailyEquity'} for c in CASES] or s['allPeriodsBoth']!=all(pe.good(idx[k,p,c]) for p in periods for c in CASES):raise ValueError('Summary row mismatch')
    groups=[]; results=[]
    for cap in pe.CAPITALS:
        keys=sorted(k for k in expected if k[1]==cap); n=len(keys);mats=[np.column_stack([curves[k,'continuous',c][2] for k in keys]) for c in CASES];dates=curves[keys[0],'continuous','base'][0]
        valid=[(i,c) for i,k in enumerate(keys) for c in CASES if np.all(curves[k,'continuous',c][1]>0)]
        boots={tag:[] for tag in valid}
        if valid:
            logs=np.column_stack([np.log1p(curves[keys[i],'continuous',c][2]) for i,c in valid])
            for length in (10,20,60):
                for tag,b in zip(valid,st.bootstrap(logs,length,reps)):boots[tag].append(b)
        g=dict(capital=cap,configs=n,cases={},walkForward=st.walkforward(keys,mats,dates,idx))
        rows=[dict(config=k,cases={},resetPeriods={p:{c:{a:idx[k,p,c][a] for a in ('returnPct','opens','fills','liquidations','maxDrawdownPct')} for c in CASES} for p in periods if p!='continuous'}) for k in keys]
        for c,m in zip(CASES,mats):
            sharpe=st.sharpe(m); hurdle=st.hurdle(sharpe,2*n);active=np.array([idx[k,'continuous',c]['opens']>0 for k in keys]); distinct=st.unique_columns(m);ad=st.unique_columns(m[:,active]) if active.any() else m[:,:0]
            g['cases'][c]=dict(active=int(active.sum()),uniquePaths=distinct.shape[1],dsrNominalTrials=2*n,dsrHurdle=hurdle,pboDistinct=st.pbo(distinct),pboActiveDistinct=st.pbo(ad))
            for i,k in enumerate(keys):
                r=idx[k,'continuous',c];rows[i]['cases'][c]=dict(**{a:b for a,b in r.items() if a!='dailyEquity'},dsr=st.dsr(m[:,i],hurdle),bootstrap=boots.get((i,c)))
        for k,r in zip(keys,rows):
            z=list(r['cases'].values());fail=[]
            if not all(primary(q) for q in z):fail.append('primary')
            if not ss[k]['allPeriodsBoth']:fail.append('allPeriods')
            if not all(q['dsr'] is not None and q['dsr']>=.95 for q in z):fail.append('dsr')
            if not all(q['bootstrap'] and all(b['simultaneousLower95Pct']>0 for b in q['bootstrap']) for q in z):fail.append('bootstrap')
            r.update(failures=fail,passesRetrospective=not fail,stressBetter=z[1]['finalUSDT']>z[0]['finalUSDT'],differentOpenCounts=z[1]['opens']!=z[0]['opens']);results.append(r)
        groups.append(g)
    return dict(version='futures-pairs-audit-v13',inputHashes=EXPECTED,configs=len(results),historicalRuns=len(idx),bootstrapReps=reps,groups=groups,candidates=results,retrospectivePasses=[r['config'] for r in results if r['passesRetrospective']],prospectiveApproved=[],limitations=['Previously inspected data; no pristine holdout.','Cash comparator only: directional hold is not a market-neutral benchmark; cash yield ignored.','DSR counts 48 nominal trials per capital, not all project trials; independence assumption.','Bootstrap uses joint case/config columns per capital and block length, not all past research; nonstationarity remains.','Walk-forward uses reset runs, not a switching strategy.','Open counts establish path differences but do not identify exact causal execution changes; no trade-level replay.','No cointegration test or historical exchange rule verification.'])

def main():
    p=argparse.ArgumentParser(description=__doc__);p.add_argument('--source',type=Path,default=SOURCE);p.add_argument('--out',type=Path,default=OUT);a=p.parse_args();raw=a.source.read_bytes();sr=a.source.with_suffix('.summary.json').read_bytes();r=build(json.loads(raw),json.loads(sr));r['sourceSHA256']=hashlib.sha256(raw).hexdigest();r['summarySHA256']=hashlib.sha256(sr).hexdigest();a.out.parent.mkdir(parents=True,exist_ok=True);atomic(a.out,r)
    for g in r['groups']:
        print('Capital',g['capital'],'cases',g['cases']);print('Walk-forward',g['walkForward'])
    for x in r['candidates']:
        if all(pe.good(q) for q in x['cases'].values()):print(x['config'],[(c,round(q['finalUSDT'],2),q['dsr'],q['bootstrap'][1]['pointwise95Pct'] if q['bootstrap'] else None) for c,q in x['cases'].items()],x['failures'],'reset',x['resetPeriods'])
    print('Retrospective passes',len(r['retrospectivePasses']),'Prospective approved 0');print('Saved',a.out)
if __name__=='__main__':main()
