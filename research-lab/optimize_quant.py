"""Hourly multi-asset Quant research. No orders, network, or changes to live cohorts."""
from __future__ import annotations
import argparse, hashlib, json, math
from pathlib import Path
import numpy as np
import optuna

BAR=900_000
HOUR=4*BAR
SYMBOLS=('BTCUSDT','ETHUSDT','SOLUSDT')
FAMILIES=('meanReversion','momentum')
INITIAL=.0011
END='2026-12-24'
COSTS={'base':(.001,.0005,.0001,1.),'stress':(.002,.001,.0005,5.)}
BASE={'entry_rsi':30,'exit_rsi':55,'move':1.,'breakout':12,'ema':21,'risk':'none','threshold':0.,'sizing':'stake10','fraction':.2}
# Choices set before inspecting new results. No tuning on 2026.
STAGES=(('forward-2025',(('2024','2024-01-01','2025-01-01'),), (('2025','2025-01-01','2026-01-01'),)),
        ('forward-2026',(('2024','2024-01-01','2025-01-01'),('2025','2025-01-01','2026-01-01')), (('2026-H1','2026-01-01','2026-07-01'),('2026-H2','2026-07-01',END))))

def ms(s): return int(np.datetime64(s,'ms').astype('int64'))
def rounded(x): return float(f'{x:.8g}')
def floor(x,step): return math.floor(x/step+1e-9)*step

def rsi32(w):
    d=np.diff(w,axis=1); g=np.maximum(d,0); l=np.maximum(-d,0)
    a=g[:,:14].mean(axis=1); b=l[:,:14].mean(axis=1)
    for j in range(14,31): a=(a*13+g[:,j])/14; b=(b*13+l[:,j])/14
    out=np.full(len(a),50.); out[(b==0)&(a>0)]=100
    ok=b>0; out[ok]=100-100/(1+a[ok]/b[ok]); return np.array([rounded(x) for x in out])

def ema32(w,n):
    e=w[:,0].copy(); alpha=2/(n+1)
    for j in range(1,32): e=w[:,j]*alpha+e*(1-alpha)
    return np.array([rounded(x) for x in e])

class Data:
    def __init__(self,start,rows,terminal,digest='synthetic'):
        self.start=start; self.rows=rows; self.terminal=terminal; self.digest=digest
        # Hourly at :15 UTC, matching latest closed candle in legacy :18 scheduler.
        self.indices=np.arange(32,len(rows[0]),dtype=int)
        self.indices=self.indices[(start+self.indices*BAR)%HOUR==BAR]
        self.times=start+self.indices*BAR
        self.prices=np.stack([a[self.indices,1] for a in rows],axis=1)
        self.closes=np.stack([a[self.indices-1,4] for a in rows],axis=1)
        self.moves=np.stack([100*(a[self.indices-1,4]/a[self.indices-2,4]-1) for a in rows],axis=1)
        self.windows=[np.lib.stride_tricks.sliding_window_view(a[:,4],32)[self.indices-32] for a in rows]
        self.rsi=np.stack([rsi32(w) for w in self.windows],axis=1)
        self.emas={}; self.breakouts={}
    def signal_arrays(self,p):
        n=p['ema']; k=p['breakout']
        if n not in self.emas: self.emas[n]=np.stack([ema32(w,n) for w in self.windows],axis=1)
        if k not in self.breakouts:
            self.breakouts[k]=np.stack([100*(a[self.indices-1,4]/np.lib.stride_tricks.sliding_window_view(a[:,2],k)[self.indices-k-1].max(axis=1)-1) for a in self.rows],axis=1)
        return self.emas[n], self.breakouts[k]
    def period(self,start,end,p):
        lo,hi=ms(start),ms(end); n=len(self.rows[0]); boundary=self.start+n*BAR
        if lo%HOUR or hi%HOUR or lo>=hi or lo<self.start or hi>boundary: raise ValueError('Unavailable period')
        a,b=np.searchsorted(self.times,[lo,hi]);
        if a==b or self.times[a]!=lo+BAR or self.times[b-1]!=hi-HOUR+BAR: raise ValueError('Missing hourly warmup/period')
        em,br=self.signal_arrays(p); ix=(hi-self.start)//BAR
        terminal=self.terminal if ix==n else [r[ix,1] for r in self.rows]
        # Only values from closed bars strictly before each sampled open.
        return list(zip(self.prices[a:b].tolist(),self.closes[a:b].tolist(),self.moves[a:b].tolist(),self.rsi[a:b].tolist(),em[a:b].tolist(),br[a:b].tolist())), list(terminal)

def load(path,end=END):
    raw=json.loads(path.read_text()); hi=ms(end)
    if raw.get('version')!=1: raise ValueError('Expected version 1 candles')
    series=[]; terminal=[]
    for s in SYMBOLS:
        a=np.asarray([r for r in raw['candles'][s] if r[0]<hi],dtype=float)
        if a.ndim!=2 or a.shape[1]!=6 or not len(a): raise ValueError('Invalid '+s)
        t=[r[1] for r in raw['candles'][s] if r[0]==hi]
        if len(t)!=1 or not math.isfinite(t[0]) or t[0]<=0: raise ValueError('Missing terminal open '+s)
        series.append(a); terminal.append(t[0])
    start=int(max(a[0,0] for a in series)); rows=[]; digest=hashlib.sha256()
    for s,a,v in zip(SYMBOLS,series,terminal):
        a=a[a[:,0]>=start]; t,o,h,l,c,vol=a.T
        if not len(a) or not np.isfinite(a).all() or t[0]!=start or t[-1]!=hi-BAR or np.any(t%BAR) or np.any(np.diff(t)!=BAR) or np.any(a[:,1:5]<=0) or np.any(vol<0) or np.any(h<np.maximum(o,c)) or np.any(l>np.minimum(o,c)): raise ValueError('Gap or invalid candles '+s)
        rows.append(a); digest.update(s.encode()); digest.update(a.astype('<f8').tobytes()); digest.update(np.asarray([v],dtype='<f8').tobytes())
    return Data(start,rows,terminal,digest.hexdigest())

class Account:
    def __init__(self,prices,cost):
        self.qty=[INITIAL,0.,0.]; self.cash=0.; self.initial=INITIAL*prices[0]; self.peak=self.initial; self.dd=0.; self.fees=0.; self.buys=self.sells=self.risk_exits=0; self.entry=[prices[0],None,None]; self.high=self.entry.copy(); self.cost=cost
    def equity(self,prices): return self.cash+sum(q*p for q,p in zip(self.qty,prices))
    def mark(self,prices):
        v=self.equity(prices); self.peak=max(self.peak,v); self.dd=max(self.dd,1-v/self.peak); return v
    def order(self,i,buy,price,budget=10.,apply=False):
        fee,slip,spread,minimum=self.cost; fill=price*(1+spread if buy else 1-spread)*(1+slip if buy else 1-slip)
        qty=floor(floor(min(self.cash,budget)/(1+fee),1e-6)/fill,1e-8) if buy else floor(self.qty[i],1e-8)
        value=qty*fill; charge=value*fee
        if qty<=0 or value<minimum or (buy and value+charge>self.cash+1e-9): return False
        if apply:
            self.fees+=charge
            if buy:
                old=self.qty[i]; self.entry[i]=((self.entry[i] or fill)*old+fill*qty)/(old+qty); self.high[i]=max(self.high[i] or fill,fill); self.qty[i]+=qty; self.cash=max(0.,self.cash-value-charge); self.buys+=1
            else:
                self.cash+=value-charge; self.qty[i]=max(0.,self.qty[i]-qty); self.entry[i]=self.high[i]=None; self.sells+=1
        return True
    def step(self,family,p,row,first):
        price,close,move,rsi,ema,br=row; self.mark(price)
        if family=='holdBTC': return
        if family=='holdUSDT':
            if first and not self.order(0,False,price[0],apply=True): raise ValueError('Cash benchmark unexecutable')
            return
        held=[i for i in range(3) if self.order(i,False,price[i])]
        # Risk checks are hourly and use only latest closed price; no intrabar assumptions.
        risks=[]
        for i in held:
            if self.entry[i] is None: continue
            if not first: self.high[i]=max(self.high[i],close[i])
            if first: continue
            x=close[i]/self.entry[i]-1; trail=close[i]/self.high[i]-1; k=p['threshold']; mode=p['risk']
            if (mode=='stop' and x<=-k) or (mode=='take' and x>=k) or (mode=='trail' and trail<=-k): risks.append(i)
        if risks:
            self.order(risks[0],False,price[risks[0]],apply=True); self.risk_exits+=1; return
        if family=='meanReversion':
            exits=sorted((i for i in held if rsi[i]>=p['exit_rsi']),key=lambda i:-rsi[i]); candidates=sorted((i for i in range(3) if i not in held and rsi[i]<=p['entry_rsi'] and move[i]<=-p['move']),key=lambda i:(rsi[i],move[i]))
        elif family=='momentum':
            exits=sorted((i for i in held if close[i]<ema[i]),key=lambda i:close[i]/ema[i]); candidates=sorted((i for i in range(3) if i not in held and br[i]>0 and close[i]>ema[i]),key=lambda i:-br[i])
        else: raise ValueError('Invalid strategy')
        if exits: self.order(exits[0],False,price[exits[0]],apply=True); return
        budget=10. if p['sizing']=='stake10' else self.equity(price)*p['fraction']
        for i in candidates:
            if self.order(i,True,price[i],budget,True): return

def simulate(data,family,p,start,end,cost):
    rows,terminal=data.period(start,end,p); a=Account(rows[0][0],cost)
    for j,row in enumerate(rows): a.step(family,p,row,j==0); a.mark(row[0])
    final=a.mark(terminal)
    return dict(initial=a.initial,final=final,returnPct=100*(final/a.initial-1),ddPct=100*a.dd,fees=a.fees,buys=a.buys,sells=a.sells,riskExits=a.risk_exits)

def parameters(family,trial):
    p=dict(BASE)
    if family=='meanReversion':
        p['entry_rsi']=trial.suggest_int('entry_rsi',15,40,step=5); p['exit_rsi']=trial.suggest_int('exit_rsi',45,75,step=5); p['move']=trial.suggest_float('move',.5,3.,step=.5)
    else:
        p['breakout']=trial.suggest_categorical('breakout',[4,8,12,16,24,30]); p['ema']=trial.suggest_categorical('ema',[9,14,21,30])
    p['risk']=trial.suggest_categorical('risk',['none','stop','take','trail'])
    if p['risk']!='none': p['threshold']=trial.suggest_float(p['risk'],.02,.20,step=.02)
    p['sizing']=trial.suggest_categorical('sizing',['stake10','fraction'])
    if p['sizing']=='fraction': p['fraction']=trial.suggest_float('fraction',.1,.8,step=.1)
    return p

def score(results): return sum(math.log1p(r['returnPct']/100)-.5*r['ddPct']/100 for r in results)/len(results)
def optimize(data,family,periods,trials,seed,log):
    sampler=optuna.samplers.TPESampler(seed=seed); study=optuna.create_study(direction='maximize',sampler=sampler)
    # Baseline included as candidate. Every trial uses only explicitly named training windows.
    baseline={'risk':'none','sizing':'stake10',**({'entry_rsi':30,'exit_rsi':55,'move':1.} if family=='meanReversion' else {'breakout':12,'ema':21})}
    study.enqueue_trial(baseline)
    def objective(t):
        p=parameters(family,t); rr=[simulate(data,family,p,s,e,c) for _,s,e in periods for c in COSTS.values()]; value=score(rr); t.set_user_attr('config',p); t.set_user_attr('results',rr)
        log.write(json.dumps(dict(family=family,trial=t.number,config=p,score=value,results=rr),allow_nan=False)+'\n'); log.flush()
        if (t.number+1)%10==0 or t.number+1==trials: print(f'{family}: {t.number+1}/{trials}',flush=True)
        return value
    study.optimize(objective,n_trials=trials,n_jobs=1); return dict(config=study.best_trial.user_attrs['config'],score=study.best_value,trial=study.best_trial.number)

def run(path,out,trials,seed=42,stages=STAGES):
    if trials<1: raise ValueError('Trials must be positive')
    if out.exists(): raise ValueError('Output exists; choose new --out')
    data=load(path,end=stages[-1][2][-1][2]); out.mkdir(parents=True); report={'version':'quant-optuna-v1','input_sha256':data.digest,'costs':COSTS,'trials_per_family_stage':trials,'seed':seed,'globally_untouched':False,'stages':{}}
    optuna.logging.set_verbosity(optuna.logging.WARNING)
    for j,(name,train,test) in enumerate(stages):
        # Train with a separate data object capped at the latest training terminal open.
        train_data=load(path,end=train[-1][2]); folder=out/name; folder.mkdir(); print('\n'+name,flush=True)
        with (folder/'trials.jsonl').open('w') as log: frozen={f:optimize(train_data,f,train,trials,seed+j*100+i,log) for i,f in enumerate(FAMILIES)}
        (folder/'frozen.json').write_text(json.dumps(frozen,indent=2,allow_nan=False)+'\n'); print('Frozen',frozen,flush=True)
        configs={f+'-original':(f,BASE) for f in FAMILIES}; configs.update({f+'-optimized':(f,frozen[f]['config']) for f in FAMILIES}); configs.update({f:(f,BASE) for f in ('holdBTC','holdUSDT')})
        results={}
        for label,s,e in test:
            results[label]={k:{cn:simulate(data,f,p,s,e,cost) for cn,cost in COSTS.items()} for k,(f,p) in configs.items()}; print('\n'+label+' | return% DD% stress% trades',flush=True)
            for k,r in sorted(results[label].items(),key=lambda x:-x[1]['base']['returnPct']):
                b=r['base']; print(f"{k:25} {b['returnPct']:9.2f} {b['ddPct']:8.2f} {r['stress']['returnPct']:9.2f} {b['buys']+b['sells']:6}",flush=True)
        report['stages'][name]={'train':train,'test':test,'training_sha256':train_data.digest,'frozen':frozen,'results':results}
        (out/'report.json').write_text(json.dumps(report,indent=2,allow_nan=False)+'\n')
    print('Saved',out,flush=True); return report

if __name__=='__main__':
    p=argparse.ArgumentParser(description=__doc__);p.add_argument('--input',type=Path,default=Path('backtests/research-candles.json'));p.add_argument('--out',type=Path,default=Path('backtests/quant-optuna-v1'));p.add_argument('--trials',type=int,default=100);p.add_argument('--seed',type=int,default=42);a=p.parse_args();run(a.input,a.out,a.trials,a.seed)
