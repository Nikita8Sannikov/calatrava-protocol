"""Offline retrospective screening, not a new unseen holdout or execution engine."""
from __future__ import annotations
import argparse, itertools, json, math, hashlib
from pathlib import Path
from statistics import NormalDist
import numpy as np

DAY=86400000
PERIODS=('2024','2025','2026-H1','2026-H2')
VERSIONS=('futures-historical-v02','futures-carver-v03','futures-turtle-v04','futures-risk-v05')
FIELDS=(('strategy','mode','leverage','marginFraction'),('strategy','mode','annualVolTarget'),('strategy','mode','riskPerN','maxUnits'),('strategy','mode','policy'))
NORMAL=NormalDist()

def key(v,r):
    return (v,r['profile'],float(r['initialUSDT']),*(r[k] for k in FIELDS[VERSIONS.index(v)]))

def rows(d,p):
    v=d['version']; a=d['periods'][p]
    if v==VERSIONS[0]:
        return [dict(r,profile='frozen',initialUSDT=d['initialUSDT'],case=c) for c in ('base','stress') for r in a['results'][c]]
    return a

def returns(e):
    e=np.asarray(e,dtype=float)
    if np.any(e<0) or not np.isfinite(e).all() or e[0]<=0: raise ValueError('Bad equity')
    if np.any((e[:-1]==0)&(e[1:]!=0)): raise ValueError('Equity after bankruptcy')
    return np.divide(e[1:]-e[:-1],e[:-1],out=np.zeros(len(e)-1),where=e[:-1]>0)

def daily(r):
    t=np.array([x[0] for x in r['dailyEquity']],dtype=np.int64)
    e=np.array([r['initialUSDT']]+[x[1] for x in r['dailyEquity']],dtype=float)
    if len(t)<2 or np.any(np.diff(t)!=DAY) or np.any(t%DAY) or not math.isclose(e[-1],r['finalUSDT'],rel_tol=1e-9,abs_tol=1e-8): raise ValueError('Daily series alignment/final mismatch')
    return t,e,returns(e)

def sharpe(x):
    x=np.asarray(x,dtype=float); s=x.std(axis=0,ddof=1); m=x.mean(axis=0)
    # A flat cash curve is a neutral rank, not an estimated Sharpe.
    return np.divide(m,s,out=np.zeros_like(m),where=s>1e-14)

def dsr(x,threshold):
    sd=x.std(ddof=1)
    if sd<=1e-14:return None
    sr=float(x.mean()/sd); z=(x-x.mean())/x.std(); skew=float(np.mean(z**3)); kurt=float(np.mean(z**4))
    denom=1-skew*sr+(kurt-1)*sr**2/4
    return NORMAL.cdf((sr-threshold)*math.sqrt(len(x)-1)/math.sqrt(denom)) if denom>0 else None

def hurdle(srs,n):
    if n<=1:return 0.
    gamma=.5772156649015329
    return float(np.std(srs,ddof=1))*((1-gamma)*NORMAL.inv_cdf(1-1/n)+gamma*NORMAL.inv_cdf(1-1/(n*math.e)))

def pbo(x,blocks=8):
    n=x.shape[1]
    if n<2:return None
    if blocks%2 or len(x)<blocks*2: raise ValueError('Bad CSCV blocks')
    # Equal contiguous blocks; discard at most blocks-1 earliest observations.
    x=x[len(x)%blocks:]; idx=np.split(np.arange(len(x)),blocks); logits=[]; neg=0; ties=0; losses=0
    for sel in itertools.combinations(range(blocks),blocks//2):
        a=np.concatenate([idx[j] for j in sel]); b=np.concatenate([idx[j] for j in range(blocks) if j not in sel]); s=sharpe(x[a]); o=sharpe(x[b]); winner=int(np.argmax(s)); q=o[winner]; less=int(np.sum(o<q-1e-12)); equal=int(np.sum(np.abs(o-q)<=1e-12)); rank=less+(equal+1)/2; w=rank/(n+1); l=math.log(w/(1-w)); logits.append(l); neg+=l<-1e-12; ties+=abs(l)<=1e-12; losses+=q<0
    return dict(trials=n,splits=len(logits),strictBelowMedian=neg/len(logits),atOrBelowMedian=(neg+ties)/len(logits),medianTies=ties,negativeOOSSharpe=float(losses/len(logits)),medianLogit=float(np.median(logits)))

def unique_columns(x):
    # exact-equivalent daily returns, with rounding only for numerical noise.
    _,ix=np.unique(np.round(x.T,12),axis=0,return_index=True); return x[:,np.sort(ix)]

def bootstrap(x, length, reps=2000, seed=20261229):
    """Circular blocks, common dates across all columns; log excess returns.
    One-sided simultaneous lower bound from max centered mean error, plus pointwise 95% CI.
    """
    n,m=x.shape; rng=np.random.default_rng(seed+length); k,rem=divmod(n,length)
    cs=np.vstack([np.zeros((1,m)),np.cumsum(np.vstack([x,x]),axis=0)])
    starts=rng.integers(0,n,size=(reps,k+(rem>0))); out=np.empty((reps,m))
    for lo in range(0,reps,128):
        a=starts[lo:lo+128]; f=a[:,:k]; sums=(cs[f+length]-cs[f]).sum(axis=1)
        if rem:sums+=cs[a[:,-1]+rem]-cs[a[:,-1]]
        out[lo:lo+len(a)]=sums/n*365
    actual=x.mean(axis=0)*365; q=np.quantile(out,[.025,.975],axis=0)
    crit=float(np.quantile(np.max(out-actual,axis=1),.95))
    return [dict(blockDays=length,annualLogExcessPct=float(actual[i]*100),pointwise95Pct=[float(q[0,i]*100),float(q[1,i]*100)],simultaneousLower95Pct=float((actual[i]-crit)*100)) for i in range(m)]

def walkforward(keys, mats, dates, resets):
    """Select by min(base,stress) historical Sharpe, then evaluate reset run next period.
    These strategy definitions already saw this history; not a prospective test.
    """
    out=[]
    for p in PERIODS[1:]:
        # The start of the test period is the previous end-of-day timestamp.
        sample=resets[(keys[0],p,'base')]; start=sample.get('dailyEquity',[[]])[0][0]-DAY if sample.get('dailyEquity') else {'2025':1735689600000,'2026-H1':1767225600000,'2026-H2':1782864000000}[p]
        train=dates<=start; a,b=(m[train] for m in mats); score=np.minimum(sharpe(a),sharpe(b)); eligible=(a.std(axis=0)>1e-14)&(b.std(axis=0)>1e-14)&(score>0)
        if not eligible.any():out.append(dict(period=p,selected='cash',baseReturnPct=0.,stressReturnPct=0.,trainingDays=int(train.sum())));continue
        j=int(np.argmax(np.where(eligible,score,-np.inf))); k=keys[j]; r,s=(resets[(k,p,c)] for c in ('base','stress'))
        out.append(dict(period=p,selected=list(k),trainingDays=int(train.sum()),trainingWorstAnnualSharpe=float(score[j]*math.sqrt(365)),baseReturnPct=r['returnPct'],stressReturnPct=s['returnPct'],baseFills=r['fills'],stressFills=s['fills'],baseLiquidations=r['liquidations'],stressLiquidations=s['liquidations']))
    return out

def build(docs, replayed=None, benchmark=None, reps=2000):
    if tuple(d['version'] for d in docs)!=VERSIONS:raise ValueError('Expected v0.2 through v0.5 in order')
    hashes={d['input_sha256'] for d in docs}
    if len(hashes)!=1:raise ValueError('Different datasets')
    reset={}; full={}; summary=[]; times=None; excluded={}
    for d in docs:
        v=d['version']; raw=rows(d,'continuous'); cnt=len(raw)//2
        for p in PERIODS:
            rr=rows(d,p)
            for r in rr:
                k=(key(v,r),p,r['case'])
                if k in reset:raise ValueError('Duplicate reset config')
                reset[k]=r
        summary.append(dict(version=v,continuousConfigs=cnt,totalRuns=sum(len(rows(d,p)) for p in (*PERIODS,'continuous')),dailyIncluded=v!=VERSIONS[0] or replayed is not None))
        if v==VERSIONS[0]:raw=replayed or []
        for r in raw:
            k=(key(v,r),r['case'])
            try:t,e,ret=daily(r)
            except ValueError as exc:
                if str(exc) not in ('Equity after bankruptcy','Bad equity'):raise
                excluded[k[0]]=str(exc);continue
            if times is None:times=t
            if not np.array_equal(times,t):raise ValueError('Different UTC dates')
            if k in full:raise ValueError('Duplicate config')
            full[k]=(r,e,ret)
    # v0.2 can be audited on reset and full outcomes even without daily replay.
    for s,d in zip(summary,docs):
        rr=rows(d,'continuous'); kset={key(d['version'],r) for r in rr}; ix={(key(d['version'],r),r['case']):r for r in rr}; good=[]
        for k in sorted(kset):
            z=[ix[(k,c)] for c in ('base','stress')]; a=all(r['opens']>0 and r['liquidations']==0 and r['finalUSDT']>r['initialUSDT'] for r in z)
            if a:good.append(dict(config=list(k),base=z[0]['finalUSDT'],stress=z[1]['finalUSDT'],worstDD=max(r['maxDrawdownPct'] for r in z)))
        s['continuousBothProfitableActiveNoLiq']=len(good);s['continuousCandidates']=sorted(good,key=lambda r:r['stress']/r['config'][2],reverse=True)
    keys=sorted({k for k,c in full if k not in excluded}); groups=[]; candidate_rows=[]
    if any((k,c) not in full for k in keys for c in ('base','stress')):raise ValueError('Unpaired daily config')
    for profile,cap in sorted({k[1:3] for k in keys}):
        kk=[k for k in keys if k[1:3]==(profile,cap)]; mats=[np.column_stack([full[(k,c)][2] for k in kk]) for c in ('base','stress')]; rr=[dict(config=list(k),cases={},resetPeriods={p:{c:reset[(k,p,c)]['returnPct'] for c in ('base','stress')} for p in PERIODS}) for k in kk]
        group=dict(profile=profile,initialUSDT=cap,configs=len(kk),walkForward=walkforward(kk,mats,times,reset),cases={})
        for c,m in zip(('base','stress'),mats):
            ss=sharpe(m); active=np.array([full[(k,c)][0]['opens']>0 for k in kk]); distinct=unique_columns(m); av=m[:,active]; dd=unique_columns(av) if av.shape[1] else av
            threshold=hurdle(ss,2*len(kk)); # sensitivity: count both cost cases as trials
            # Only log-valid paths; ruined paths cannot pass admission.
            valid=np.array([np.all(full[(k,c)][1]>0) for k in kk]); inds=np.where(valid)[0]; log=np.log1p(m[:,valid]); boot={i:{} for i in inds}
            references={'cash':np.zeros(len(times))}
            if benchmark is not None: references['perpetualPriceNoCosts']=np.diff(np.log(np.asarray(benchmark)))
            for ref,b in references.items():
                if len(b)!=len(times):raise ValueError('Benchmark dates mismatch')
                for i in inds:boot[i][ref]=[]
                for L in (10,20,60):
                    if len(inds):
                        for i,z in zip(inds,bootstrap(log-b[:,None],L,reps)):boot[i][ref].append(z)
            group['cases'][c]=dict(active=int(active.sum()),uniqueReturnPaths=int(distinct.shape[1]),dsrDailyHurdle=threshold,dsrAssumedTrials=2*len(kk),pboAll=pbo(m),pboDistinct=pbo(distinct),pboActiveDistinct=pbo(dd))
            for i,k in enumerate(kk):
                r,e,_=full[(k,c)]; rr[i]['cases'][c]=dict(finalUSDT=r['finalUSDT'],returnPct=r['returnPct'],maxDrawdownPct=r['maxDrawdownPct'],fills=r['fills'],opens=r['opens'],liquidations=r['liquidations'],annualSharpe=float(ss[i]*math.sqrt(365)) if m[:,i].std()>1e-14 else None,dsr=dsr(m[:,i],threshold),bootstrap=boot.get(i))
        for k,r in zip(kk,rr):
            z=list(r['cases'].values()); failures=[]
            if not all(x['opens']>0 and x['fills']>=20 and x['returnPct']>0 and x['liquidations']==0 and x['maxDrawdownPct']<=30 for x in z):failures.append('continuous activity/profit/no liquidation/DD<=30%/20 fills')
            if not all(reset[(k,p,c)]['opens']>0 and reset[(k,p,c)]['liquidations']==0 and reset[(k,p,c)]['returnPct']>0 for p in PERIODS for c in ('base','stress')):failures.append('active positive no liquidation in every reset period and case')
            if not all(x['dsr'] is not None and x['dsr']>=.95 for x in z):failures.append('DSR>=0.95 both cases')
            if benchmark is None:failures.append('missing perpetual price benchmark')
            if not all(x['bootstrap'] and all(q['simultaneousLower95Pct']>0 for ar in x['bootstrap'].values() for q in ar) for x in z):failures.append('simultaneous block-bootstrap lower bound >0 vs references')
            r['screenFailures']=failures;r['passesRetrospectiveScreen']=not failures
        candidate_rows.extend(rr); groups.append(group)
    return dict(version='futures-statistical-v06',input_sha256=next(iter(hashes)),summary=summary,groups=groups,candidates=candidate_rows,excludedDailyPaths=[{'config':list(k),'reason':v} for k,v in sorted(excluded.items())],retrospectivePasses=[r['config'] for r in candidate_rows if r['passesRetrospectiveScreen']],prospectiveApproved=[],limitations=['All history was used in research; no pristine holdout. No live approval.', 'Invalid zero-recovery or negative equity paths excluded in both scenarios and recorded; no eligibility.', 'v0.1 synthetic spot-derived funding baseline excluded from common actual-data panel. v0.2 daily replay optional.', 'DSR uses daily Sharpe and observed cross-trial variance; assumes independent observations and uses nominal trial count within capital/rules group, not all historical research. Serial dependence and correlated trials limit interpretation.', 'CSCV ranks flat paths at zero; distinct and active-only sensitivities reported. Active-only filtering uses full history; diagnostic, not prospective.', 'Walk-forward ranks saved continuous curves on past days and evaluates independent reset runs. Not executable switch portfolio, no combined equity claimed.', 'Bootstrap circular blocks of log returns; simultaneous bounds per group, case, block size and reference, not a global proof; nonstationary regimes and model selection remain.', 'Perpetual price benchmark ignores costs/funding, is a reference, not a spot backtest.', 'Historical exchange rules unverified; screening thresholds chosen after exploration.'])

def main():
    p=argparse.ArgumentParser(description=__doc__);p.add_argument('--dir',type=Path,default=Path('backtests'));p.add_argument('--history',type=Path,default=Path('backtests/bybit-futures-v02/bybit-linear-btcusdt.json'));p.add_argument('--skip-replay',action='store_true');p.add_argument('--out',type=Path,default=Path('backtests/futures-statistical-v06.json'));a=p.parse_args()
    docs=[json.loads((a.dir/(v+'.json')).read_text()) for v in VERSIONS]
    replayed=benchmark=None
    if not a.skip_replay:
        from replay_v02 import replay
        replayed,benchmark=replay(docs[0],a.history)
    d=build(docs,replayed,benchmark)
    for g in d['groups']:
        print(g['profile'],g['initialUSDT'],'configs',g['configs'],'PBO distinct base/stress',*[g['cases'][c]['pboDistinct'] for c in ('base','stress')],flush=True)
        for w in g['walkForward']:print('WF',w,flush=True)
    print('Retrospective passes:',len(d['retrospectivePasses']),'Prospective approved: 0',flush=True)
    a.out.parent.mkdir(parents=True,exist_ok=True); tmp=a.out.with_suffix('.tmp');tmp.write_text(json.dumps(d,allow_nan=False,separators=(',',':'))+'\n');tmp.replace(a.out);print('Saved',a.out,flush=True)

if __name__=='__main__':main()
