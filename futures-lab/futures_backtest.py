"""Offline BTC linear perpetual screening; spot OHLC proxy, not exchange execution."""
from __future__ import annotations
import argparse, hashlib, json, math
from dataclasses import dataclass, asdict
from pathlib import Path
from datetime import datetime, timezone
import numpy as np

BAR=900_000; DAY=96*BAR; FUND=32*BAR; START=50.
LEV=(1,2,3,5,10,20,40); FRACTIONS=(.25,1.)
# Only directional signals are reused; optimized EMA exits/sizing are NOT reproduced.
SIGNALS={'cross50_200':('cross',50,200,0.),'band50':('band',50,200,.02),
         'vol50':('vol',50,200,.01),'band95':('band',95,200,.035),
         'vol100':('vol',100,200,.02)}
PERIODS=(('2024','2024-01-01','2025-01-01'),('2025','2025-01-01','2026-01-01'),
         ('2026-H1','2026-01-01','2026-07-01'),('2026-H2','2026-07-01','2026-12-24'),
         ('continuous','2024-01-01','2026-12-24'))
@dataclass(frozen=True)
class Costs:
    fee:float=.00055; slip:float=.0005; mm:float=.005
    funding:float=.0001; adverse_funding:bool=False
    min_notional:float=100.; qty_step:float=.001
SCENARIOS={'base':Costs(),'stress':Costs(fee=.0011,slip=.0015,mm=.01,funding=.0003,adverse_funding=True)}

def ms(s): return int(datetime.fromisoformat(s).replace(tzinfo=timezone.utc).timestamp()*1000)
def load(path):
    raw=json.loads(path.read_text()); end=ms('2026-12-24')
    if raw.get('version')!=1: raise ValueError('Expected research history version 1')
    a=np.asarray([r for r in raw['candles']['BTCUSDT'] if r[0]<end],dtype=float)
    terminal=[r[1] for r in raw['candles']['BTCUSDT'] if r[0]==end]
    if a.ndim!=2 or a.shape[1]!=6 or len(a)<96 or not np.isfinite(a).all() or len(terminal)!=1 or not math.isfinite(terminal[0]) or terminal[0]<=0: raise ValueError('Invalid OHLCV/terminal')
    t,o,h,l,c,v=a.T
    if np.any(t%BAR) or np.any(np.diff(t)!=BAR) or np.any(a[:,1:5]<=0) or np.any(v<0) or np.any(h<np.maximum(o,c)) or np.any(l>np.minimum(o,c)) or t[-1]!=end-BAR: raise ValueError('Gap or malformed OHLCV')
    return a,float(terminal[0]),hashlib.sha256(a.astype('<f8').tobytes()+np.asarray(terminal,dtype='<f8').tobytes()).hexdigest()

def daily_signals(a):
    first=int(a[0,0]); offset=(-first)%DAY//BAR
    if (len(a)-offset)%96: raise ValueError('Incomplete terminal day')
    close=a[offset+95::96,4]; day0=first+offset*BAR
    ema={}
    for n in {x for _,f,s,_ in SIGNALS.values() for x in (f,s)}:
        v=np.full(len(close),np.nan)
        if len(close)>=n:
            v[n-1]=close[:n].mean()
            for i in range(n,len(close)): v[i]=v[i-1]+2/(n+1)*(close[i]-v[i-1])
        ema[n]=v
    vol=np.full(len(close),np.nan); rets=close[1:]/close[:-1]-1
    for i in range(20,len(close)): vol[i]=rets[i-20:i].std()
    # Features for today's trading refer to yesterday's completed UTC day.
    result={}
    for name,(kind,f,s,b) in SIGNALS.items():
        x=ema[f]/ema[s]-1 if kind=='cross' else close/ema[f]-1
        band=np.maximum(b,vol) if kind=='vol' else np.full(len(close),b)
        states={}; prev=1
        for i,(z,w) in enumerate(zip(x,band)):
            if not math.isfinite(z) or not math.isfinite(w): continue
            if z>w: prev=1
            elif z< -w: prev=-1
            states[day0+(i+1)*DAY]=prev
        result[name]=states
    return result

class Account:
    def __init__(self,lev,fraction,cost,initial=START):
        self.lev=lev; self.fraction=fraction; self.c=cost; self.cash=initial
        self.margin=0.; self.qty=0.; self.side=0; self.entry=0.
        self.fees=0.; self.funding=0.; self.liq_loss=0.; self.liquidations=0; self.opens=0; self.closes=0; self.skips=0
        self.peak=initial; self.dd=0.; self.min_equity=initial; self.first6x=None
    def exit_price(self,p): return p*(1-self.side*self.c.slip)
    def position_net(self,p):
        f=self.exit_price(p); return self.margin+self.side*self.qty*(f-self.entry)-self.qty*f*self.c.fee
    def net(self,p): return self.cash+max(0.,self.position_net(p)) if self.side else self.cash
    def mark(self,p,t,hit=False):
        e=self.net(p); self.peak=max(self.peak,e); self.dd=max(self.dd,1-e/self.peak); self.min_equity=min(self.min_equity,e)
        if hit and e>=6*START and self.first6x is None: self.first6x=t
    def open(self,side,p):
        assert not self.side and side in (-1,1)
        fill=p*(1+side*self.c.slip); budget=self.cash*self.fraction
        # Opening margin plus entry fee and a conservative close-fee allowance.
        unit=fill*(1/self.lev+self.c.fee*2*(1+self.c.slip))
        qty=math.floor(budget/unit/self.c.qty_step+1e-10)*self.c.qty_step
        if qty<=0 or qty*fill+1e-8<self.c.min_notional: self.skips+=1; return False
        margin=qty*fill/self.lev; fee=qty*fill*self.c.fee
        if margin+fee>self.cash+1e-9: raise AssertionError('Overspend')
        self.cash-=margin+fee; self.margin=margin; self.qty=qty; self.side=side; self.entry=fill; self.fees+=fee; self.opens+=1
        return True
    def clear(self): self.margin=0.; self.qty=0.; self.side=0; self.entry=0.
    def close(self,p):
        assert self.side
        f=self.exit_price(p); fee=self.qty*f*self.c.fee
        self.cash+=max(0.,self.position_net(p)); self.fees+=fee; self.closes+=1; self.clear()
    def fund(self,p):
        if not self.side: return
        # Conservative isolated-only debit, no automatic transfer from cash.
        amount=self.qty*p*self.c.funding*(1 if self.c.adverse_funding else self.side)
        self.margin-=amount; self.funding+=amount
    def liquidation(self,p):
        # Proxy maintenance + closing fee. Full isolated margin is lost;
        # no exchange tier deductions/partial liquidation/mark history modeled.
        if self.side and self.margin+self.side*self.qty*(p-self.entry)<=self.qty*p*(self.c.mm+self.c.fee):
            self.liq_loss+=max(0.,self.margin); self.liquidations+=1; self.clear(); return True
        return False

def simulate(rows,terminal,states,mode,lev,fraction,cost):
    a=Account(lev,fraction,cost); first=rows[0][0]; prev_signal=None; locked=False
    for t,o,h,l,c in rows:
        # Existing position meets gap risk and funding before discretionary exits.
        if a.liquidation(o): locked=True
        if t%FUND==0 and a.side:
            a.fund(o)
            if a.liquidation(o): locked=True
        a.mark(o,t,True)
        if t%DAY==0 or prev_signal is None:
            signal=states[t-t%DAY]
            if prev_signal is not None and signal!=prev_signal: locked=False
            prev_signal=signal
            want=1 if signal==1 else (-1 if mode=='long-short' else 0)
            if a.side and a.side!=want: a.close(o)
            if not a.side and want and not locked: a.open(want,o)
            a.mark(o,t,True)
        if a.side:
            adverse=l if a.side==1 else h
            # Check adverse extreme before close, with no optimistic intrabar TP.
            if a.liquidation(adverse): locked=True
            a.mark(adverse,t)
        a.mark(c,t+BAR,True)
    end=rows[-1][0]+BAR
    if a.liquidation(terminal): pass
    a.mark(terminal,end,True)
    final=a.net(terminal)
    elapsed=None if a.first6x is None else (a.first6x-first)/DAY
    return dict(finalUSDT=final,returnPct=100*(final/START-1),maxDrawdownPct=100*a.dd,
                minEquity=a.min_equity,liquidations=a.liquidations,opens=a.opens,closes=a.closes,skips=a.skips,
                feesPaid=a.fees,fundingNetPaid=a.funding,liquidatedMargin=a.liq_loss,first6xDays=elapsed,
                reached300Within7d=elapsed is not None and elapsed<=7,reached300Within30d=elapsed is not None and elapsed<=30,
                endPosition=a.side)

def run(path,out):
    a,terminal,digest=load(path); signals=daily_signals(a); first=int(a[0,0]); data={}
    for name,lo,hi in PERIODS:
        start,end=ms(lo),ms(hi); i,j=(start-first)//BAR,(end-first)//BAR
        if i<0 or j>len(a) or i>=j: raise ValueError('Missing period '+name)
        rows=[(int(t),float(o),float(h),float(l),float(c)) for t,o,h,l,c in a[i:j,:5]]
        final_open=terminal if j==len(a) else float(a[j,1]); result={}
        for scen,cost in SCENARIOS.items():
            result[scen]=[]
            for strategy,states in signals.items():
                if any(t not in states for t in range(start,end,DAY)): raise ValueError('Missing daily EMA warmup: '+strategy)
                for mode in ('long-flat','long-short'):
                    for lev in LEV:
                        for f in FRACTIONS:
                            result[scen].append(dict(strategy=strategy,mode=mode,leverage=lev,marginFraction=f,**simulate(rows,final_open,states,mode,lev,f,cost)))
        data[name]={'cashControl':START,'spotBTCControl':START*final_open/rows[0][1], 'results':result}
        base=result['base']; stress={(x['strategy'],x['mode'],x['leverage'],x['marginFraction']):x for x in result['stress']}
        print('\n'+name+' | $50 start | spot buy/hold %.2f | cash 50.00'%data[name]['spotBTCControl'],flush=True)
        print('signal mode lev margin final$ DD% liq stress$ stressLiq trades days-to-$300',flush=True)
        for r in sorted(base,key=lambda x:x['finalUSDT'],reverse=True)[:12]:
            s=stress[(r['strategy'],r['mode'],r['leverage'],r['marginFraction'])]
            print(f"{r['strategy']:12} {r['mode']:10} {r['leverage']:2}x {r['marginFraction']:4.0%} {r['finalUSDT']:10.2f} {r['maxDrawdownPct']:6.1f} {r['liquidations']:3} {s['finalUSDT']:10.2f} {s['liquidations']:3} {r['opens']:4} {r['first6xDays']}",flush=True)
        for scen,rr in result.items():
            print(scen, 'configs',len(rr),'no entries',sum(x['opens']==0 for x in rr),'any liquidation',sum(x['liquidations']>0 for x in rr),'hit $300 in 7d',sum(x['reached300Within7d'] for x in rr),'in 30d',sum(x['reached300Within30d'] for x in rr),flush=True)
    report={'version':'futures-proxy-v1','input_sha256':digest,'initialUSDT':START,'proxySpotOHLC':True,'historicalFunding':False,'scenarios':{k:asdict(v) for k,v in SCENARIOS.items()},'signals':SIGNALS,'periods':data}
    out.parent.mkdir(parents=True,exist_ok=True); tmp=out.with_suffix('.tmp');tmp.write_text(json.dumps(report,indent=2,allow_nan=False)+'\n');tmp.replace(out); print('Saved',out)
if __name__=='__main__':
    p=argparse.ArgumentParser(description=__doc__);p.add_argument('--input',type=Path,default=Path('backtests/research-candles.json'));p.add_argument('--out',type=Path,default=Path('backtests/futures-proxy-v1.json'));x=p.parse_args();run(x.input,x.out)
