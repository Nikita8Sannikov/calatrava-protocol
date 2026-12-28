"""v0.34: offline Optuna search; freeze on development before later evaluation."""
from __future__ import annotations
import argparse
import hashlib
import json
import math
from pathlib import Path
import numpy as np
import pandas as pd
import optuna
import catboost_backtest as ex
from catboost_regime import sma_ema
import robustness_backtest as robustness
import sizing_backtest as sizing

FAMILIES = ('cross', 'band', 'volatility', 'adaptive')
DEV = (('2024', '2024-01-01', '2025-01-01'), ('2025', '2025-01-01', '2026-01-01'))
EVAL = (('validation', '2026-01-01', '2026-07-01'), ('final', '2026-07-01', '2026-12-24'), ('continuous', '2024-01-01', '2026-12-24'))
SCENARIOS = {k: robustness.SCENARIOS[k] for k in ('base', 'combined_stress')}
DEFAULT = {'fast':50,'slow':200,'band':.02,'vol_floor':.01,'exit':'none','sizing':'full','split':.5}


def load(path, end):
    """Only opens through end boundary, closes strictly before it. Complete UTC days."""
    raw=json.loads(path.read_text())
    if raw.get('version')!=1: raise ValueError('Expected history version 1')
    hi=ex.ms(end)
    rows=np.asarray([r for r in raw['candles']['BTCUSDT'] if r[0]<hi],dtype=np.float64)
    if rows.ndim!=2 or rows.shape[1]!=6 or len(rows)<96 or not np.isfinite(rows).all(): raise ValueError('Invalid OHLCV')
    t,o,h,l,c,v=rows.T
    if (np.any(t%ex.BAR) or np.any(np.diff(t)!=ex.BAR) or np.any(rows[:,1:5]<=0) or np.any(v<0) or np.any(h<np.maximum(o,c)) or np.any(l>np.minimum(o,c)) or t[-1]!=hi-ex.BAR): raise ValueError('Invalid aligned OHLCV')
    terminal=[r[1] for r in raw['candles']['BTCUSDT'] if r[0]==hi]
    if len(terminal)!=1 or not math.isfinite(terminal[0]) or terminal[0]<=0: raise ValueError('Missing terminal open')
    s=pd.Series(c,index=pd.to_datetime(t.astype('int64'),unit='ms',utc=True))
    groups=s.resample('D'); daily=groups.last().loc[groups.size()==96]
    if daily.empty or not daily.index.equals(pd.date_range(daily.index[0],daily.index[-1],freq='D')): raise ValueError('Missing complete daily history')
    digest=hashlib.sha256(rows.astype('<f8').tobytes()+np.asarray(terminal,dtype='<f8').tobytes()).hexdigest()
    return Data(int(t[0]),np.r_[o,terminal],np.r_[np.nan,c],daily,digest)


class Data:
    def __init__(self,start,opens,previous_closes,daily,digest='synthetic'):
        self.start,self.opens,self.closes,self.daily,self.digest=start,opens,previous_closes,daily,digest
        self.ema={}
        self.vol=daily.pct_change(fill_method=None).rolling(20).std(ddof=0).shift(1)
        self.close=daily.shift(1)
    def ema_for(self,n):
        if n not in self.ema: self.ema[n]=sma_ema(self.daily,n).shift(1)
        return self.ema[n]
    def period(self,start,end):
        lo,hi=ex.ms(start),ex.ms(end)
        if lo%ex.DAY or hi%ex.DAY or hi<=lo or lo<self.start or (lo-self.start)%ex.BAR or hi>self.start+(len(self.opens)-1)*ex.BAR: raise ValueError('Unavailable aligned period')
        a,b=(lo-self.start)//ex.BAR,(hi-self.start)//ex.BAR
        return self.opens[a:b+1],self.closes[a:b+1],pd.date_range(start,end,inclusive='left',freq='D',tz='UTC')
    def signals(self,days,family,p):
        if family not in (*FAMILIES,'holdBTC','holdUSDT'): raise ValueError('Unknown family')
        vol=self.vol.reindex(days).to_numpy()
        if family in ('holdBTC','holdUSDT'):
            return [(np.full(len(days),1. if family=='holdBTC' else -1.),np.zeros(len(days)))],np.zeros(len(days))
        e=self.ema_for(p['fast']).reindex(days).to_numpy()
        c=self.close.reindex(days).to_numpy()
        if family in ('cross','adaptive'):
            slow=self.ema_for(p['slow']).reindex(days).to_numpy(); cross=(e/slow-1,np.zeros(len(days)))
        if family in ('band','adaptive','volatility'):
            band=np.maximum(p['vol_floor'],vol) if family=='volatility' else np.full(len(days),p['band'])
            price=(c/e-1,band)
        pairs=[cross,price] if family=='adaptive' else [cross] if family=='cross' else [price]
        if not np.isfinite(vol).all() or any(not np.isfinite(x).all() or not np.isfinite(b).all() for x,b in pairs): raise ValueError('Insufficient warmup')
        return pairs,vol


def params(family,trial):
    p=dict(DEFAULT)
    p['fast']=trial.suggest_int('fast',10,100,step=5)
    if family in ('cross','adaptive'): p['slow']=trial.suggest_int('slow',110,300,step=10)
    if family in ('band','adaptive'): p['band']=trial.suggest_float('band',.005,.05,step=.005)
    if family=='volatility': p['vol_floor']=trial.suggest_float('vol_floor',.005,.025,step=.005)
    if family=='adaptive': p['split']=trial.suggest_float('split',.1,.9,step=.1)
    p['exit']=trial.suggest_categorical('exit',['none','stop','take','trail'])
    if p['exit']=='stop': p['threshold']=trial.suggest_float('stop',.02,.20,step=.01)
    if p['exit']=='take': p['threshold']=trial.suggest_float('take',.05,.50,step=.05)
    if p['exit']=='trail': p['threshold']=trial.suggest_float('trail',.03,.25,step=.01)
    p['sizing']=trial.suggest_categorical('sizing',['full','fixed','vol'])
    if p['sizing']!='full': p['cap']=trial.suggest_float('cap',.1,1.,step=.1)
    if p['sizing']=='vol': p['vol_target']=trial.suggest_float('vol_target',.005,.05,step=.005)
    return p


class Sleeve:
    def __init__(self,btc,price):
        self.a=ex.Account(btc=btc,peak=btc*price,peak_btc=btc)
        self.entry=self.high=price
        self.locked=self.pending=False
        self.risk_exits=self.risk_signals=0
    def step(self,price,close,day,signal,band,vol,p):
        a=self.a
        if day:
            a.target=True if signal>band else False if signal<-band else a.target
            if not a.target: self.locked=False
        if p['exit']!='none' and self.entry is not None and close is not None and not self.pending:
            self.high=max(self.high,close)
            k=p['threshold']; kind=p['exit']
            if (close<=self.entry*(1-k) if kind=='stop' else close>=self.entry*(1+k) if kind=='take' else close<=self.high*(1-k)):
                self.pending=True; self.risk_signals+=1
        if self.pending:
            if a.execute(False,price):
                self.risk_exits+=1; self.pending=False; self.locked=a.target; self.entry=self.high=None
                return True
            return False
        if not day: return False
        desired=0. if self.locked or not a.target else 1.
        if desired and p['sizing']!='full':
            desired=p['cap']
            if p['sizing']=='vol' and vol>0: desired=min(desired,p['vol_target']/vol)
        before=a.btc
        if p['sizing']=='full':
            filled=a.execute(True,price) if desired and a.cash>=ex.MIN_ORDER else a.execute(False,price) if not desired and a.btc>0 else False
        else:
            equity=a.cash+a.btc*price
            exceeds=p['cap']<1 and a.btc*price/equity>p['cap']+1e-9
            filled=sizing.rebalance(a,price,desired,deadband=0. if exceeds else sizing.BAND)
        if filled:
            if a.btc<1e-8: self.entry=self.high=None
            elif a.btc>before:
                self.entry=price if self.entry is None else (before*self.entry+(a.btc-before)*price)/a.btc
                self.high=price if self.high is None else max(price,self.high)
        return filled


def simulate(data,family,p,start,end):
    opens,closes,days=data.period(start,end)
    pairs,vol=data.signals(days,family,p)
    weights=(p['split'],1-p['split']) if family=='adaptive' else (1.,)
    sleeves=[Sleeve(ex.INITIAL_BTC*w,float(opens[0])) for w in weights]
    initial=ex.INITIAL_BTC*float(opens[0]); peak=initial; dd=0.; exposure=0.
    # Lists avoid repeated numpy scalar conversion during the hot loop.
    opens=opens.tolist(); closes=closes.tolist(); signals=[(x.tolist(),b.tolist()) for x,b in pairs]; vols=vol.tolist()
    btc=ex.INITIAL_BTC; cash=0.; n=len(opens)-1
    for i,price in enumerate(opens):
        v=cash+btc*price; peak=max(peak,v); dd=max(dd,1-v/peak)
        if i==n: break
        day=i%96==0; d=i//96
        if day or p['exit']!='none':
            for s,(x,b) in zip(sleeves,signals):
                if family=='holdBTC' or (family=='holdUSDT' and i>0): continue
                if s.step(price,None if i==0 else closes[i],day,x[d],b[d],vols[d],p):
                    btc=sum(z.a.btc for z in sleeves); cash=sum(z.a.cash for z in sleeves)
                    v=cash+btc*price; peak=max(peak,v); dd=max(dd,1-v/peak)
                elif family=='holdUSDT' and i==0: raise ValueError('Initial cash conversion failed')
        exposure+=btc*price/(cash+btc*price)
    return dict(finalUSDT=v,returnUSDTpct=100*(v/initial-1),maxDrawdownUSDTpct=100*dd,
                initialUSDT=initial,buys=sum(s.a.buys for s in sleeves),sells=sum(s.a.sells for s in sleeves),
                feesUSDT=sum(s.a.fees for s in sleeves),riskExits=sum(s.risk_exits for s in sleeves),
                avgBTCExposurePct=100*exposure/n,skips=sum(s.a.skips for s in sleeves))


def evaluate(data,family,p,periods):
    result={}
    for name,scenario in SCENARIOS.items():
        with robustness.costs(scenario):
            result[name]={k:simulate(data,family,p,a,b) for k,a,b in periods}
    return result


def score(results):
    rows=[r for v in results.values() for r in v.values()]
    return sum(math.log(r['finalUSDT']/r['initialUSDT']) for r in rows)/len(rows)-.5*max(r['maxDrawdownUSDTpct'] for r in rows)/100


def atomic(path,value):
    tmp=path.with_suffix(path.suffix+'.tmp'); tmp.write_text(json.dumps(value,indent=2,allow_nan=False)+'\n'); tmp.replace(path)


def seed_params(family):
    p={'fast':50,'exit':'none','sizing':'full'}
    if family in ('cross','adaptive'): p['slow']=200
    if family in ('band','adaptive'): p['band']=.02
    if family=='volatility': p['vol_floor']=.01
    if family=='adaptive': p['split']=.5
    yield p
    yield {**p,'exit':'stop','stop':.05}
    yield {**p,'sizing':'vol','cap':1.,'vol_target':.02,'exit':'stop','stop':.05}


def run(path,out,trials,seed):
    if trials<3: raise ValueError('At least 3 trials per family')
    train=load(path,'2026-01-01')
    # Check complete coverage and longest EMA warmup before creating any study.
    for _,a,b in DEV:
        _,_,days=train.period(a,b)
        train.signals(days,'adaptive',{**DEFAULT,'slow':300})
    out.mkdir(parents=True,exist_ok=False)
    frozen={}
    optuna.logging.set_verbosity(optuna.logging.WARNING)
    for i,family in enumerate(FAMILIES):
        study=optuna.create_study(direction='maximize',sampler=optuna.samplers.TPESampler(seed=seed+i))
        for p in seed_params(family): study.enqueue_trial(p)
        def objective(trial):
            p=params(family,trial); results=evaluate(train,family,p,DEV); value=score(results)
            trial.set_user_attr('config',p); trial.set_user_attr('development',results)
            return value
        def log(study,trial):
            with (out/'trials.jsonl').open('a') as f:
                f.write(json.dumps(dict(family=family,number=trial.number,state=trial.state.name,score=trial.value,params=trial.params,**trial.user_attrs),allow_nan=False)+'\n')
            if (trial.number+1)%10==0 or trial.number+1==trials: print(f'{family}: {trial.number+1}/{trials} | best {study.best_value:.5f}',flush=True)
        study.optimize(objective,n_trials=trials,n_jobs=1,callbacks=[log])
        best=study.best_trial
        frozen[family]=dict(config=best.user_attrs['config'],score=best.value,trial=best.number,development=best.user_attrs['development'])
        print('Frozen',family,frozen[family]['config'],flush=True)
    # No validation data were used by the optimizer. Write choices before reading later candles.
    manifest=dict(version='ema-optuna-v1',research_only=True,seed=seed,trials_per_family=trials,development_sha256=train.digest,
                  optuna_version=optuna.__version__,score='mean log net equity ratio across 2024/2025 x base/stress - 0.5 * worst drawdown fraction',
                  global_untouched_holdout=False,dev_periods=DEV,eval_periods=EVAL,scenarios=SCENARIOS,selected=frozen)
    atomic(out/'frozen.json',manifest)
    later=load(path,'2026-12-24')
    # Recheck that development prefix did not change between reads.
    if load(path,'2026-01-01').digest!=train.digest: raise ValueError('Development data changed during search')
    results={}
    for family in (*FAMILIES,'holdBTC','holdUSDT'):
        results[family+'-baseline']=evaluate(later,family,DEFAULT,(*DEV,*EVAL))
        if family in frozen: results[family+'-optimized']=evaluate(later,family,frozen[family]['config'],(*DEV,*EVAL))
    report={**manifest,'evaluation_sha256':later.digest,'results':results}
    atomic(out/'report.json',report)
    for period,_,_ in (*DEV,*EVAL):
        print('\n'+period+' | net USDT return / max DD / stress return')
        for n,r in sorted(results.items(),key=lambda kv:kv[1]['base'][period]['returnUSDTpct'],reverse=True):
            x=r['base'][period]; y=r['combined_stress'][period]
            print(f'{n:23} {x["returnUSDTpct"]:8.2f}%  {x["maxDrawdownUSDTpct"]:7.2f}%  {y["returnUSDTpct"]:8.2f}%  trades {x["buys"]+x["sells"]:3}')
    print('Saved',out,flush=True)
    return report


if __name__=='__main__':
    p=argparse.ArgumentParser(description=__doc__)
    p.add_argument('--input',type=Path,default=Path('backtests/research-candles.json'))
    p.add_argument('--out',type=Path,default=Path('backtests/ema-optuna-v1'))
    p.add_argument('--trials',type=int,default=50,help='trials per family (4 families)')
    p.add_argument('--seed',type=int,default=42)
    a=p.parse_args();run(a.input,a.out,a.trials,a.seed)
