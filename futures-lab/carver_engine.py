"""v0.3: offline Carver-inspired BTC perpetual position sizing (no exchange orders)."""
from __future__ import annotations
import argparse, json, math
from pathlib import Path
from dataclasses import replace, asdict
import numpy as np
from futures_backtest import BAR, DAY, PERIODS, ms
from futures_historical import load, HistoricalAccount, CASES, SURCHARGE

PAIRS=((8,32),(16,64),(32,128))
CAL_END=ms('2024-01-01')
VOL_WINDOW=35
TARGETS=(.20,.40,.80)  # exploratory annual portfolio vol targets; not estimates of optimal risk
CAP=2.0  # target notional/equity at daily decision, not venue leverage or an intraday guarantee
LEVERAGE=5  # fixed isolated margin setting; effective exposure varies
BUFFER=.10  # fraction of target quantity; reductions to zero never buffered
STRATEGIES=('ewmac16_64','ensemble','ensemble-sign')
CAPITALS=(50.,500.)  # second is a diagnostic of contract granularity, not a funding recommendation


def ema(x,n):
    out=np.full(len(x),np.nan)
    if len(x)>=n:
        out[n-1]=np.mean(x[:n]); alpha=2/(n+1)
        for i in range(n,len(x)): out[i]=out[i-1]+alpha*(x[i]-out[i-1])
    return out


def forecasts(trade):
    first=int(trade[0,0]); offset=(-first)%DAY//BAR
    if (len(trade)-offset)%96: raise ValueError('Incomplete UTC daily history')
    close=trade[offset+95::96,4]; d0=first+offset*BAR
    days=d0+(np.arange(len(close),dtype=np.int64)+1)*DAY # first decision AFTER close
    returns=close[1:]/close[:-1]-1
    retvol=np.full(len(close),np.nan); pricevol=np.full(len(close),np.nan)
    diff=np.diff(close)
    for i in range(VOL_WINDOW,len(close)):
        retvol[i]=np.std(returns[i-VOL_WINDOW:i],ddof=1)*math.sqrt(365)
        pricevol[i]=np.std(diff[i-VOL_WINDOW:i],ddof=1)
    raw={}; scalars={}; counts={}
    for f,s in PAIRS:
        r=np.divide(ema(close,f)-ema(close,s),pricevol,out=np.full(len(close),np.nan),where=pricevol>0)
        cal=r[(days<=CAL_END)&np.isfinite(r)]
        if len(cal)<60 or np.mean(np.abs(cal))<1e-12: raise ValueError('Insufficient 2023 forecast calibration')
        scalar=10/np.mean(np.abs(cal)); raw[(f,s)]=np.clip(r*scalar,-20,20)
        scalars[f'{f}_{s}']=float(scalar); counts[f'{f}_{s}']=len(cal)
    single=raw[(16,64)]; combined=np.mean(np.stack(list(raw.values())),axis=0)
    states={}
    for i,t in enumerate(days):
        if t<CAL_END or not math.isfinite(combined[i]) or not math.isfinite(retvol[i]) or retvol[i]<=0: continue
        states[int(t)]=(float(single[i]),float(combined[i]),float(retvol[i]))
    return states,scalars,counts


def desired(forecast,vol,target,mode):
    if not math.isfinite(forecast) or not math.isfinite(vol) or vol<=0: raise ValueError('Invalid forecast/volatility')
    w=max(-CAP,min(CAP,forecast/10*target/vol))
    return max(0.,w) if mode=='long-flat' else w


def units(q,step): return max(0,math.floor(q/step+1e-9))


class DynamicAccount(HistoricalAccount):
    def __init__(self,cost,initial):
        super().__init__(LEVERAGE,1.,cost,initial=initial)
        self.initial=initial; self.adds=0; self.reductions=0; self.turnover=0.; self.slippage=0.; self.risk_skips=0; self.buffer_skips=0; self.margin_skips=0
    def record_fill(self,q,p,fill):
        self.turnover+=q*fill; self.slippage+=q*abs(fill-p)
    def add(self,side,q,p):
        if self.side not in (0,side): raise AssertionError('Opposite position')
        fill=p*(1+side*self.c.slip); step=self.c.qty_step
        requested=units(q,step); affordable=units(self.cash/(fill*(1/self.lev+2*self.c.fee*(1+self.c.slip))),step)
        q=min(requested,affordable)*step
        if q<=0 or q*fill+1e-8<self.c.min_notional:
            self.skips+=1
            if affordable<requested: self.margin_skips+=1
            elif q<=0: self.skip_qty+=1
            else: self.skip_min_notional+=1
            return False
        m=q*fill/self.lev; fee=q*fill*self.c.fee
        if m+fee>self.cash+1e-8: raise AssertionError('Overspend')
        old=self.qty; self.entry=(old*self.entry+q*fill)/(old+q); self.qty=old+q; self.margin+=m; self.cash=max(0.,self.cash-m-fee); self.fees+=fee
        if not self.side: self.opens+=1
        else: self.adds+=1
        self.side=side; self.record_fill(q,p,fill); return True
    def reduce(self,q,p):
        if not self.side: return
        q=min(q,self.qty); f=self.exit_price(p)
        if q<=0: return
        # Full exit follows v0.2. Partial exits release proportional isolated margin.
        # If exit proceeds for a partial are negative, conservatively close the full sleeve.
        proportion=q/self.qty; released=self.margin*proportion
        proceeds=released+self.side*q*(f-self.entry)-q*f*self.c.fee
        if proceeds<0 and q<self.qty-1e-10: q=self.qty; proportion=1.; released=self.margin; proceeds=self.position_net(p)
        self.cash+=max(0.,proceeds); self.fees+=q*f*self.c.fee; self.record_fill(q,p,f)
        if q>=self.qty-1e-10: self.closes+=1; self.clear()
        else: self.qty-=q; self.margin-=released; self.reductions+=1
    def rebalance(self,w,p,locked):
        side=1 if w>0 else -1 if w<0 else 0
        if self.side and self.side!=side: self.reduce(self.qty,p)
        if not side or locked: return
        step=self.c.qty_step; current=units(self.qty,step)
        # Floor to avoid forcing a position that exceeds the risk target. Use
        # adverse fill estimate for new notional, liquidation value for equity.
        eq=self.net(p); target=abs(w)*eq/(p*(1+self.c.slip)); goal=units(target,step)
        if goal==current:
            if not current: self.risk_skips+=1
            return
        if current and goal and abs(current*step-target)<=BUFFER*target:
            self.buffer_skips+=1; return
        if goal<current: self.reduce((current-goal)*step,p)
        else: self.add(side,(goal-current)*step,p)


def simulate(rows,terminal,states,strategy,mode,vol_target,cost,case,initial):
    a=DynamicAccount(cost,initial); last_sign=0; locked=False; exposures=[]; daily=[]; fees_before=0.
    for t,o,h,l,c,mo,mh,ml,mc,rate in rows:
        if a.liquidation(mo): locked=True
        if a.side and rate is not None:
            a.historical_fund(mo,rate,SURCHARGE if case=='stress' else 0)
            if a.liquidation(mo): locked=True
        a.mark(o,t)
        if t%DAY==0:
            single,combo,vol=states[t]; f=single if strategy=='ewmac16_64' else combo
            if strategy=='ensemble-sign': f=10*(1 if f>0 else -1 if f<0 else 0)
            w=desired(f,vol,vol_target,mode); sign=1 if w>0 else -1 if w<0 else 0
            if sign!=last_sign: locked=False
            last_sign=sign; a.rebalance(w,o,locked)
            if a.liquidation(mo): locked=True
            a.mark(o,t); exposures.append(a.side*a.qty*o/max(a.net(o),1e-12))
        if a.side:
            adverse=l if a.side==1 else h
            if a.liquidation(ml if a.side==1 else mh): locked=True
            a.mark(adverse,t)
        a.mark(c,t+BAR)
        if (t+BAR)%DAY==0: daily.append([t+BAR,a.net(c)])
    p,m=terminal; a.liquidation(m); a.mark(p,rows[-1][0]+BAR)
    final=a.net(p); daily[-1]=[daily[-1][0],final]
    return dict(finalUSDT=final,returnPct=100*(final/initial-1),maxDrawdownPct=100*a.dd,minEquity=a.min_equity,
        liquidations=a.liquidations,opens=a.opens,closes=a.closes,adds=a.adds,reductions=a.reductions,fills=a.opens+a.closes+a.adds+a.reductions,
        feesPaid=a.fees,fundingNetPaid=a.funding,fundingEvents=a.funding_events,turnoverUSDT=a.turnover,slippageUSDT=a.slippage,
        riskTooSmallDays=a.risk_skips,skipMinNotional=a.skip_min_notional,skipQty=a.skip_qty,skipMargin=a.margin_skips,bufferSkips=a.buffer_skips,
        avgAbsDecisionExposure=float(np.mean(np.abs(exposures))),maxAbsDecisionExposure=float(np.max(np.abs(exposures))),
        lost25pct=a.min_equity<=.75*initial,lost50pct=a.min_equity<=.5*initial,lost90pct=a.min_equity<=.1*initial,
        dailyEquity=daily,endPosition=a.side)


def rule_costs(rules):
    lot=rules['instrument']['lotSizeFilter']; tier=next(x for x in rules['riskTiers'] if x['isLowestRisk']==1)
    step=float(lot['qtyStep']); minimum=float(lot['minOrderQty']); notional=float(lot['minNotionalValue']); mm=float(tier['maintenanceMargin'])
    if not (step==minimum and step>0 and notional>0 and 0<mm<1 and float(tier['maxLeverage'])>=LEVERAGE): raise ValueError('Unsupported instrument snapshot')
    return {'frozen':{c:CASES[c] for c in ('base','stress')},'snapshot':{c:replace(CASES[c],qty_step=step,min_notional=notional,mm=mm if c=='base' else max(mm,CASES[c].mm)) for c in ('base','stress')}}


def run(path,out):
    trade,mark,funding,digest,rules=load(path); first=int(trade[0,0]); j0=(ms(PERIODS[-1][2])-first)//BAR
    states,scalars,counts=forecasts(trade[:j0]); profiles=rule_costs(rules); results={}
    print('Frozen 2023 forecast scalars:',scalars,'calibration days:',counts,flush=True)
    print('Rule profiles (snapshot is sensitivity, NOT historical rules):', {p:{c:asdict(k) for c,k in v.items()} for p,v in profiles.items()},flush=True)
    for name,lo,hi in PERIODS:
        start,end=ms(lo),ms(hi); i,j=(start-first)//BAR,(end-first)//BAR
        if any(t not in states for t in range(start,end,DAY)): raise ValueError('Missing daily forecast '+name)
        rows=[(int(trade[k,0]),*map(float,trade[k,1:5]),*map(float,mark[k,1:5]),funding.get(int(trade[k,0]))) for k in range(i,j)]
        terminal=(float(trade[j,1]),float(mark[j,1])); rr=[]
        for profile,cs in profiles.items():
            for initial in CAPITALS:
                for strategy in STRATEGIES:
                    for mode in ('long-flat','long-short'):
                        for target in TARGETS:
                            for case,cost in cs.items():
                                rr.append(dict(profile=profile,initialUSDT=initial,strategy=strategy,mode=mode,annualVolTarget=target,case=case,**simulate(rows,terminal,states,strategy,mode,target,cost,case,initial)))
                group=[r for r in rr if r['profile']==profile and r['initialUSDT']==initial]; key=lambda r:(r['strategy'],r['mode'],r['annualVolTarget']); b={key(r):r for r in group if r['case']=='base'}; s={key(r):r for r in group if r['case']=='stress'}
                print(name,profile,initial,'runs',len(group),'active base',sum(r['opens']>0 for r in b.values()),'active stress',sum(r['opens']>0 for r in s.values()),flush=True)
                for k in sorted(b,key=lambda k:min(b[k]['finalUSDT'],s[k]['finalUSDT']),reverse=True)[:5]:
                    x,y=b[k],s[k];print(k,'base/stress',round(x['finalUSDT'],2),round(y['finalUSDT'],2),'DD%',round(x['maxDrawdownPct'],1),round(y['maxDrawdownPct'],1),'liq',x['liquidations'],y['liquidations'],'fills',x['fills'],y['fills'],flush=True)
        results[name]=rr
    key=lambda r:(r['profile'],r['initialUSDT'],r['strategy'],r['mode'],r['annualVolTarget']); common=[]
    for k in {key(r) for r in results['continuous']}:
        group=[r for rr in results.values() for r in rr if key(r)==k]
        if len(group)==2*len(PERIODS) and all(r['opens'] and r['liquidations']==0 and r['finalUSDT']>r['initialUSDT'] for r in group): common.append(dict(profile=k[0],initialUSDT=k[1],strategy=k[2],mode=k[3],annualVolTarget=k[4],worstReturnPct=min(r['returnPct'] for r in group),worstDDPct=max(r['maxDrawdownPct'] for r in group)))
    print('Same active profitable zero-liquidation config in every period and case:',len(common),flush=True)
    report=dict(version='futures-carver-v03',input_sha256=digest,historicalRulesVerified=False,forecastScalars=scalars,calibrationCounts=counts,calibrationEndInclusive='2024-01-01T00:00:00Z decision (2023 closes)',pairs=PAIRS,annualVolTargets=TARGETS,exposureTargetCap=CAP,isolatedLeverage=LEVERAGE,buffer=BUFFER,stressFundingDebitPerEvent=SURCHARGE,ruleProfiles={p:{c:asdict(k) for c,k in v.items()} for p,v in profiles.items()},allPeriodsBothScenarios=sorted(common,key=lambda x:(x['profile'],x['initialUSDT'],x['strategy'],x['mode'],x['annualVolTarget'])),periods=results)
    out.parent.mkdir(parents=True,exist_ok=True); tmp=out.with_suffix('.tmp');tmp.write_text(json.dumps(report,allow_nan=False,separators=(',',':'))+'\n');tmp.replace(out);print('Saved',out,flush=True)

if __name__=='__main__':
    p=argparse.ArgumentParser(description=__doc__);p.add_argument('--input',type=Path,default=Path('backtests/bybit-futures-v02/bybit-linear-btcusdt.json'));p.add_argument('--out',type=Path,default=Path('backtests/futures-carver-v03.json'));a=p.parse_args();run(a.input,a.out)
