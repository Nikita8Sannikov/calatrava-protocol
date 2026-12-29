"""v0.4 offline, single-market adaptation of original Turtle rules. No orders."""
from __future__ import annotations
import argparse, json, math
from dataclasses import asdict, dataclass
from pathlib import Path
import numpy as np
from futures_backtest import BAR, DAY, PERIODS, ms
from futures_historical import load, SURCHARGE
from carver_engine import DynamicAccount, rule_costs, units, CAPITALS, CAP, LEVERAGE

SYSTEMS=('s1-filtered','s1-unfiltered','s2')
RISKS=(.005,.01,.02) # equity per N: .01 is classic, others sensitivity
MAX_UNITS=(1,4)
TICK=.1 # fixed assumption, current snapshot; not a verified historical tick

@dataclass(frozen=True)
class Levels:
    n:float; high20:float; low20:float; high55:float; low55:float; high10:float; low10:float
    def entry(self,n): return (self.high20,self.low20) if n==20 else (self.high55,self.low55)
    def exit(self,system,side):
        return (self.low20 if system=='s2' else self.low10)-TICK if side==1 else (self.high20 if system=='s2' else self.high10)+TICK


def daily_levels(trade):
    first=int(trade[0,0]); assert first%DAY==0 and len(trade)%96==0
    bars=trade[:,1:5].reshape(-1,96,4); hi=bars[:,:,1].max(axis=1); lo=bars[:,:,2].min(axis=1); cl=bars[:,-1,3]
    tr=hi-lo; tr[1:]=np.maximum(tr[1:],np.maximum(abs(hi[1:]-cl[:-1]),abs(lo[1:]-cl[:-1])))
    n=float(tr[:20].mean()); out={}
    for i in range(20,len(hi)+1):
        if i>20: n=float((19*n+tr[i-1])/20)
        if i>=55 and n>0:
            out[first+i*DAY]=Levels(n,float(max(hi[i-20:i])),float(min(lo[i-20:i])),float(max(hi[i-55:i])),float(min(lo[i-55:i])),float(max(hi[i-10:i])),float(min(lo[i-10:i])))
    return out


def breakout(o,h,l,prev,levels,days,day_open,mode):
    """Crossing, not repeated re-entry beyond a threshold. Gap fills at open.
    Both directions touched without an identifiable opening trigger -> skip.
    """
    high,low=levels.entry(days); up=high+TICK; dn=low-TICK
    if o>=up and (day_open or prev<up): return (1,o)
    if mode=='long-short' and o<=dn and (day_open or prev>dn): return (-1,o)
    long=h>=up and o<up
    short=mode=='long-short' and l<=dn and o>dn
    if long==short: return None
    return (1,up) if long else (-1,dn)


def stop_fill(side,stop,o,h,l):
    if side==1: return min(o,stop) if l<=stop else None
    return max(o,stop) if h>=stop else None


def shadow_winners(rows,levels):
    """Virtual 20/10 system independent of actual orders/capital/direction.
    Flag at bar start, with warmup from 2023; stop first on ambiguity.
    No fees/pyramiding for this hypothetical breakout filter.
    """
    out={}; winner=False; side=0; entry=stop=0.; prev=rows[0][1]
    for t,o,h,l,c,*_ in rows:
        lv=levels.get(t-t%DAY)
        if lv is None: prev=c; continue
        out[t]=winner
        existing=bool(side)
        if side:
            channel=lv.exit('s1-filtered',side)
            sf=stop_fill(side,stop,o,h,l); cf=stop_fill(side,channel,o,h,l)
            if (side==1 and o<=stop) or (side==-1 and o>=stop): winner=False; side=0
            elif (side==1 and o<=channel) or (side==-1 and o>=channel): winner=side*(o-entry)>0; side=0
            elif sf is not None: winner=False; side=0
            elif cf is not None: winner=side*(cf-entry)>0; side=0
        if not existing:
            hit=breakout(o,h,l,prev,lv,20,t%DAY==0,'long-short')
            if hit:
                side,entry=hit; stop=entry-side*2*lv.n
                if stop_fill(side,stop,o,h,l) is not None: winner=False; side=0
        prev=c
    return out


def unit_qty(equity,n,risk,step): return units(equity*risk/n,step)*step


def simulate(rows,terminal,levels,winners,system,mode,risk,max_units,cost,case,initial):
    a=DynamicAccount(cost,initial); daily=[]; prev=rows[0][1]; count=0; stop=last_fill=n0=q0=0.; skipped=ambiguous=stops=channels=filtered=0
    def add_unit(side,p,q):
        # Never round up or force leverage to pass min order. Cap total
        # notional at decision time; actual exposure can drift afterwards.
        eq=a.net(p); fill=p*(1+cost.slip)
        q=min(q,units(max(0.,CAP*eq/fill-a.qty),cost.qty_step)*cost.qty_step)
        if q<=0: return False
        return a.add(side,q,p)
    def adverse(t,o,h,l,mh,ml,lv,allow_channel=True):
        nonlocal stops,channels
        if not a.side: return False
        side=a.side; adverse_price=l if side==1 else h
        # Unknown trade/mark path: prioritize mark liquidation over an
        # intrabar stop, but known opening gaps have been handled earlier.
        if a.liquidation(ml if side==1 else mh): a.mark(adverse_price,t); return True
        ch=lv.exit(system,side)
        effective=(max(stop,ch) if side==1 else min(stop,ch)) if allow_channel else stop
        p=stop_fill(side,effective,o,h,l)
        if p is not None:
            a.mark(p,t); a.reduce(a.qty,p); a.mark(p,t)
            if effective==stop: stops+=1
            else: channels+=1
            return True
        a.mark(adverse_price,t);return False
    for t,o,h,l,c,mo,mh,ml,mc,rate in rows:
        lv=levels[t-t%DAY]; had=bool(a.side); blocked=False
        if a.liquidation(mo): blocked=True
        if a.side and rate is not None:
            a.historical_fund(mo,rate,SURCHARGE if case=='stress' else 0.)
            if a.liquidation(mo): blocked=True
        a.mark(o,t)
        if a.side:
            # Gap-through stop/exit at opening trade price before later extremes.
            ch=lv.exit(system,a.side); eff=max(stop,ch) if a.side==1 else min(stop,ch)
            if (a.side==1 and o<=eff) or (a.side==-1 and o>=eff):
                a.reduce(a.qty,o);a.mark(o,t);blocked=True
                if eff==stop:stops+=1
                else:channels+=1
            elif adverse(t,o,h,l,mh,ml,lv): blocked=True
        if not blocked and not had and not a.side:
            days=55 if system=='s2' or (system=='s1-filtered' and winners[t]) else 20
            if system=='s1-filtered' and winners[t]:
                if breakout(o,h,l,prev,lv,20,t%DAY==0,mode): filtered+=1
            hit=breakout(o,h,l,prev,lv,days,t%DAY==0,mode)
            if hit:
                side,p=hit; n0=lv.n; q0=unit_qty(a.net(p),n0,risk,cost.qty_step)
                if add_unit(side,p,q0):
                    count=1;last_fill=p*(1+side*cost.slip);stop=last_fill-side*2*n0
                    # Treat adverse extremum as possibly after entry. Only
                    # stop, not a channel exit, on this ambiguous entry bar.
                    a.mark(p,t);adverse(t,p,h,l,mh,ml,lv,False)
                else: skipped+=1
            else:
                up,dn=lv.entry(days)
                if mode=='long-short' and h>=up+TICK and l<=dn-TICK: ambiguous+=1
        elif not blocked and had and a.side and count<max_units:
            side=a.side; trigger=last_fill+side*.5*n0
            if (side==1 and h>=trigger) or (side==-1 and l<=trigger):
                p=max(o,trigger) if side==1 else min(o,trigger)
                if add_unit(side,p,q0):
                    count+=1; last_fill=p*(1+side*cost.slip); candidate=last_fill-side*2*n0
                    stop=max(stop,candidate) if side==1 else min(stop,candidate)
                    a.mark(p,t);adverse(t,p,h,l,mh,ml,lv,False)
                else: skipped+=1
        a.mark(c,t+BAR)
        if (t+BAR)%DAY==0: daily.append([t+BAR,a.net(c)])
        prev=c
    p,m=terminal;a.liquidation(m);a.mark(p,rows[-1][0]+BAR);final=a.net(p);daily[-1][1]=final
    return dict(finalUSDT=final,returnPct=100*(final/initial-1),maxDrawdownPct=100*a.dd,minEquity=a.min_equity,
        liquidations=a.liquidations,opens=a.opens,closes=a.closes,adds=a.adds,fills=a.opens+a.closes+a.adds+a.reductions,
        feesPaid=a.fees,fundingNetPaid=a.funding,fundingEvents=a.funding_events,turnoverUSDT=a.turnover,slippageUSDT=a.slippage,
        skippedUnits=skipped,ambiguousEntryBars=ambiguous,filteredSignals=filtered,stopExits=stops,channelExits=channels,
        lost25pct=bool(a.min_equity<=.75*initial),lost50pct=bool(a.min_equity<=.5*initial),lost90pct=bool(a.min_equity<=.1*initial),dailyEquity=daily,endPosition=a.side)


def run(path,out):
    trade,mark,funding,digest,rules=load(path); first=int(trade[0,0]); j0=(ms(PERIODS[-1][2])-first)//BAR
    levels=daily_levels(trade[:j0]);profiles=rule_costs(rules)
    rows=[(int(trade[k,0]),*map(float,trade[k,1:5]),*map(float,mark[k,1:5]),funding.get(int(trade[k,0]))) for k in range(j0)]
    winners=shadow_winners(rows,levels);results={}
    key=lambda r:(r['profile'],r['initialUSDT'],r['strategy'],r['mode'],r['riskPerN'],r['maxUnits'])
    for name,lo,hi in PERIODS:
        i,j=(ms(lo)-first)//BAR,(ms(hi)-first)//BAR; rr=[]; section=rows[i:j]; terminal=(float(trade[j,1]),float(mark[j,1]))
        for profile,cs in profiles.items():
            for initial in CAPITALS:
                for system in SYSTEMS:
                    for mode in ('long-flat','long-short'):
                        for risk in RISKS:
                            for mx in MAX_UNITS:
                                for case,cost in cs.items():
                                    rr.append(dict(profile=profile,initialUSDT=initial,strategy=system,mode=mode,riskPerN=risk,maxUnits=mx,case=case,**simulate(section,terminal,levels,winners,system,mode,risk,mx,cost,case,initial)))
                group=[r for r in rr if r['profile']==profile and r['initialUSDT']==initial];b={key(r):r for r in group if r['case']=='base'};s={key(r):r for r in group if r['case']=='stress'}
                print(name,profile,initial,'runs',len(group),'active base/stress',sum(r['opens']>0 for r in b.values()),sum(r['opens']>0 for r in s.values()),flush=True)
                for k in sorted(b,key=lambda k:min(b[k]['finalUSDT'],s[k]['finalUSDT']),reverse=True)[:5]:
                    x,y=b[k],s[k];print(k[2:],'base/stress',round(x['finalUSDT'],2),round(y['finalUSDT'],2),'DD%',round(x['maxDrawdownPct'],1),round(y['maxDrawdownPct'],1),'liq',x['liquidations'],y['liquidations'],'fills',x['fills'],y['fills'],flush=True)
        results[name]=rr
    common=[]
    for k in sorted({key(r) for r in results['continuous']}):
        g=[r for rr in results.values() for r in rr if key(r)==k]
        if len(g)==2*len(PERIODS) and all(r['opens'] and not r['liquidations'] and r['finalUSDT']>r['initialUSDT'] for r in g):common.append(dict(config=k,worstReturnPct=min(r['returnPct'] for r in g),worstDDPct=max(r['maxDrawdownPct'] for r in g)))
    print('Same active profitable zero-liquidation config in every period and case:',len(common),flush=True)
    report=dict(version='futures-turtle-v04',input_sha256=digest,historicalRulesVerified=False,systems=SYSTEMS,riskPerN=RISKS,maxUnits=MAX_UNITS,isolatedLeverage=LEVERAGE,exposureTargetCap=CAP,tickAssumption=TICK,stressFundingDebitPerEvent=SURCHARGE,ruleProfiles={p:{c:asdict(k) for c,k in v.items()} for p,v in profiles.items()},intrabarPolicy='adverse-first, one addition per bar, no same-bar reentry, ambiguous two-sided breakouts skipped',allPeriodsBothScenarios=common,periods=results)
    out.parent.mkdir(parents=True,exist_ok=True);tmp=out.with_suffix('.tmp');tmp.write_text(json.dumps(report,allow_nan=False,separators=(',',':'))+'\n');tmp.replace(out);print('Saved',out,flush=True)

if __name__=='__main__':
    p=argparse.ArgumentParser(description=__doc__);p.add_argument('--input',type=Path,default=Path('backtests/bybit-futures-v02/bybit-linear-btcusdt.json'));p.add_argument('--out',type=Path,default=Path('backtests/futures-turtle-v04.json'));a=p.parse_args();run(a.input,a.out)
