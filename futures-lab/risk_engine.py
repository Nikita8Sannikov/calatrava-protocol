"""v0.5: offline directional risk overlays, no exchange access or orders."""
from __future__ import annotations
import argparse, json, math
from dataclasses import asdict
from pathlib import Path
import numpy as np
from futures_backtest import BAR, DAY, PERIODS, ms, daily_signals
from futures_historical import load, SURCHARGE
from carver_engine import DynamicAccount, forecasts, desired, rule_costs, units, CAPITALS, CAP

SIGNALS=('cross50_200','carver','hybrid')
POLICIES=('control','cppi','drawdown','combined')
LEVERAGE=2  # same isolated leverage in all arms; not target portfolio exposure
VOL_TARGET=.40
FLOOR=.80
MULTIPLIER=3.
SOFT_DD=.10
HARD_DD=.25
ADD_BUFFER=.10


def target_signal(strategy, state, cross, mode):
    _,combo,vol=state
    w=desired(combo,vol,VOL_TARGET,mode)
    if strategy=='cross50_200': return float(cross if mode=='long-short' else max(0,cross))
    if strategy=='carver': return w
    if strategy=='hybrid': return w if w*cross>0 else 0.
    raise ValueError('Unknown signal')


def risk_target(w,equity,peak,initial,policy):
    if policy not in POLICIES or not all(math.isfinite(v) for v in (w,equity,peak,initial)) or peak<=0 or initial<=0: raise ValueError('Invalid risk inputs')
    if equity<=0: return 0.
    limit=CAP
    if policy in ('cppi','combined'):
        limit=min(limit,MULTIPLIER*max(0.,equity-FLOOR*initial)/equity)
    magnitude=min(abs(w),limit)
    if policy in ('drawdown','combined'):
        dd=max(0.,1-equity/peak)
        magnitude*=max(0.,min(1.,(HARD_DD-dd)/(HARD_DD-SOFT_DD)))
    return math.copysign(magnitude,w) if magnitude else 0.


class RiskAccount(DynamicAccount):
    def __init__(self,cost,initial):
        super().__init__(cost,initial);self.lev=LEVERAGE
    def rebalance_risk(self,w,p,locked):
        side=1 if w>0 else -1 if w<0 else 0
        if self.side and self.side!=side: self.reduce(self.qty,p)
        if not side or locked:return
        step=self.c.qty_step; current=units(self.qty,step)
        target=abs(w)*self.net(p)/(p*(1+self.c.slip));goal=units(target,step)
        if goal==current:
            if not current:self.risk_skips+=1
            return
        # Never buffer a required reduction. Adds can be buffered, identically across arms.
        if goal<current:self.reduce((current-goal)*step,p)
        elif current and abs(current*step-target)<=ADD_BUFFER*target:self.buffer_skips+=1
        else:self.add(side,(goal-current)*step,p)


def daily_stats(daily,initial):
    e=np.array([initial]+[x[1] for x in daily],dtype=float)
    if len(e)<2:return dict(annualVolPct=None,sharpe=None,dailyES95Pct=None,worstDayPct=None)
    r=np.divide(e[1:]-e[:-1],e[:-1],out=np.zeros(len(e)-1),where=e[:-1]>0)
    sd=float(np.std(r,ddof=1)) if len(r)>1 else 0.
    tail=np.sort(r)[:max(1,math.ceil(.05*len(r)))]
    return dict(annualVolPct=100*sd*math.sqrt(365),sharpe=float(np.mean(r)/sd*math.sqrt(365)) if sd>1e-12 else None,dailyES95Pct=float(-100*np.mean(tail)),worstDayPct=float(100*min(r)))


def simulate(rows,terminal,states,cross,strategy,mode,policy,cost,case,initial):
    if not rows:raise ValueError('Empty period')
    a=RiskAccount(cost,initial);daily=[];locked=False;last_sign=0;reduced_days=0;zero_days=0;exposure=[]
    for t,o,h,l,c,mo,mh,ml,mc,rate in rows:
        if a.liquidation(mo):locked=True
        if a.side and rate is not None:
            a.historical_fund(mo,rate,SURCHARGE if case=='stress' else 0.)
            if a.liquidation(mo):locked=True
        a.mark(o,t)
        if t%DAY==0:
            w=target_signal(strategy,states[t],cross[t],mode)
            sign=1 if w>0 else -1 if w<0 else 0
            if sign!=last_sign:locked=False
            last_sign=sign
            target=risk_target(w,a.net(o),a.peak,initial,policy)
            if abs(target)<abs(w)-1e-12:reduced_days+=1
            if w and not target:zero_days+=1
            a.rebalance_risk(target,o,locked)
            if a.liquidation(mo):locked=True
            a.mark(o,t);exposure.append(a.qty*o/max(a.net(o),1e-12))
        if a.side:
            adverse=l if a.side==1 else h
            if a.liquidation(ml if a.side==1 else mh):locked=True
            a.mark(adverse,t)
        a.mark(c,t+BAR)
        if (t+BAR)%DAY==0:daily.append([int(t+BAR),float(a.net(c))])
    p,m=terminal;a.liquidation(m);a.mark(p,rows[-1][0]+BAR)
    final=float(a.net(p));daily[-1][1]=final
    return dict(finalUSDT=final,returnPct=100*(final/initial-1),maxDrawdownPct=100*a.dd,minEquity=a.min_equity,
        liquidations=a.liquidations,opens=a.opens,closes=a.closes,adds=a.adds,reductions=a.reductions,fills=a.opens+a.closes+a.adds+a.reductions,
        feesPaid=a.fees,fundingNetPaid=a.funding,fundingEvents=a.funding_events,turnoverUSDT=a.turnover,slippageUSDT=a.slippage,
        riskTooSmallDays=a.risk_skips,skipMinNotional=a.skip_min_notional,skipQty=a.skip_qty,skipMargin=a.margin_skips,bufferSkips=a.buffer_skips,
        riskReducedDays=reduced_days,riskBlockedDays=zero_days,avgAbsDecisionExposure=float(np.mean(exposure)),maxAbsDecisionExposure=float(max(exposure)),
        floorBreached=bool(a.min_equity<FLOOR*initial),floorShortfallUSDT=max(0.,FLOOR*initial-a.min_equity),
        lost25pct=bool(a.min_equity<=.75*initial),lost50pct=bool(a.min_equity<=.5*initial),lost90pct=bool(a.min_equity<=.1*initial),
        dailyEquity=daily,endPosition=a.side,**daily_stats(daily,initial))


def key(r):return (r['profile'],r['initialUSDT'],r['strategy'],r['mode'],r['policy'])


def run(path,out):
    trade,mark,funding,digest,rules=load(path);first=int(trade[0,0]);j0=(ms(PERIODS[-1][2])-first)//BAR
    states,scalars,counts=forecasts(trade[:j0]);cross=daily_signals(trade[:j0,:6])['cross50_200'];profiles=rule_costs(rules);results={};comparisons=[]
    for name,lo,hi in PERIODS:
        start,end=ms(lo),ms(hi);i,j=(start-first)//BAR,(end-first)//BAR
        if i<0 or j>=len(trade) or i>=j or any(t not in states or t not in cross for t in range(start,end,DAY)):raise ValueError('Missing period data '+name)
        rows=[(int(trade[k,0]),*map(float,trade[k,1:5]),*map(float,mark[k,1:5]),funding.get(int(trade[k,0]))) for k in range(i,j)]
        terminal=(float(trade[j,1]),float(mark[j,1]));rr=[]
        for profile,cs in profiles.items():
            for initial in CAPITALS:
                group=[]
                for strategy in SIGNALS:
                    for mode in ('long-flat','long-short'):
                        for policy in POLICIES:
                            for case,cost in cs.items():
                                group.append(dict(profile=profile,initialUSDT=initial,strategy=strategy,mode=mode,policy=policy,case=case,**simulate(rows,terminal,states,cross,strategy,mode,policy,cost,case,initial)))
                rr.extend(group);b={key(r):r for r in group if r['case']=='base'};s={key(r):r for r in group if r['case']=='stress'}
                print(name,profile,initial,'runs',len(group),'active base/stress',sum(r['opens']>0 for r in b.values()),sum(r['opens']>0 for r in s.values()),flush=True)
                for k in sorted(b,key=lambda k:min(b[k]['finalUSDT'],s[k]['finalUSDT']),reverse=True)[:5]:
                    x,y=b[k],s[k];print(k[2:],'base/stress',round(x['finalUSDT'],2),round(y['finalUSDT'],2),'DD%',round(x['maxDrawdownPct'],1),round(y['maxDrawdownPct'],1),'liq',x['liquidations'],y['liquidations'],'fills',x['fills'],y['fills'],flush=True)
                for policy in POLICIES[1:]:
                    for case in cs:
                        pairs=[(r,next(c for c in group if key(c)==(*key(r)[:-1],'control') and c['case']==case)) for r in group if r['policy']==policy and r['case']==case]
                        comparisons.append(dict(period=name,profile=profile,initialUSDT=initial,policy=policy,case=case,pairs=len(pairs),bothActive=sum(bool(r['opens'] and c['opens']) for r,c in pairs),returnImproved=sum(r['returnPct']>c['returnPct']+1e-9 for r,c in pairs),drawdownReduced=sum(r['maxDrawdownPct']<c['maxDrawdownPct']-1e-9 for r,c in pairs),floorBreaches=sum(r['floorBreached'] for r,c in pairs)))
        results[name]=rr
    common=[]
    for k in sorted({key(r) for r in results['continuous']}):
        group=[r for rr in results.values() for r in rr if key(r)==k]
        if len(group)==2*len(PERIODS) and all(r['opens'] and not r['liquidations'] and r['returnPct']>0 for r in group):common.append(dict(zip(('profile','initialUSDT','strategy','mode','policy'),k)))
    report=dict(version='futures-risk-v05',input_sha256=digest,historicalRulesVerified=False,forecastScalars=scalars,calibrationCounts=counts,isolatedLeverage=LEVERAGE,exposureTargetCap=CAP,annualVolTarget=VOL_TARGET,cppiFloor=FLOOR,cppiMultiplier=MULTIPLIER,softDrawdown=SOFT_DD,hardDrawdown=HARD_DD,stressFundingDebitPerEvent=SURCHARGE,signals=SIGNALS,policies=POLICIES,ruleProfiles={p:{c:asdict(v) for c,v in cs.items()} for p,cs in profiles.items()},pairedComparisons=comparisons,allPeriodsBothScenarios=common,periods=results)
    out.parent.mkdir(parents=True,exist_ok=True);tmp=out.with_suffix('.tmp');tmp.write_text(json.dumps(report,allow_nan=False,separators=(',',':'))+'\n');tmp.replace(out)
    print('Same active profitable zero-liquidation config in every period and case:',len(common),flush=True);print('Saved',out,flush=True)

if __name__=='__main__':
    p=argparse.ArgumentParser(description=__doc__);p.add_argument('--input',type=Path,default=Path('backtests/bybit-futures-v02/bybit-linear-btcusdt.json'));p.add_argument('--out',type=Path,default=Path('backtests/futures-risk-v05.json'));a=p.parse_args();run(a.input,a.out)
