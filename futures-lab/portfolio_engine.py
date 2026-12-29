"""v0.8: shared USDT wallet, independent isolated margins, no exchange orders."""
from __future__ import annotations
import argparse,itertools,json,math
from pathlib import Path
import numpy as np
from futures_backtest import BAR,DAY,PERIODS,ms,daily_signals
from futures_historical import SURCHARGE
from carver_engine import DynamicAccount,forecasts,units,CAPITALS
from risk_engine import target_signal,risk_target,daily_stats
import turtle_engine as turtle
from multi_asset_engine import load_asset,turtle_tick
from download_multi_history import SYMBOLS,ROOT,BTC,dataset_path
from download_bybit_history import atomic

VERSION='futures-portfolio-v08'
OUT=Path('backtests/futures-portfolio-v08.json')
BASKETS=tuple((s,) for s in SYMBOLS)+(('ETHUSDT','SOLUSDT'),tuple(SYMBOLS))

def configurations():
    # Fixed small factorial screen; v0.7 is seen history, not a holdout.
    for s,m,p in itertools.product(('cross50_200','carver'),('long-flat','long-short'),('control','drawdown')):
        yield ('daily',s,m,p)
    for s,u in itertools.product(turtle.SYSTEMS,(1,4)):
        yield ('turtle',s,'long-short',.02,u)

class Wallet:
    def __init__(self,costs,initial,lev):
        self.cash=float(initial);self.initial=float(initial);self.peak=float(initial);self.dd=0.;self.minimum=float(initial)
        self.a={s:DynamicAccount(c,initial) for s,c in costs.items()}
        for a in self.a.values():a.cash=0.;a.lev=lev
    def call(self,s,method,*args):
        a=self.a[s];assert a.cash==0
        a.cash=self.cash
        try:return getattr(a,method)(*args)
        finally:self.cash=a.cash;a.cash=0.
    def net(self,prices):return self.cash+sum(a.net(prices[s]) for s,a in self.a.items())
    def gross(self,prices):return sum(a.qty*prices[s] for s,a in self.a.items())
    def mark(self,prices,adverse=False):
        v=self.net(prices)
        if not adverse:self.peak=max(self.peak,v)
        self.minimum=min(self.minimum,v);self.dd=max(self.dd,1-v/self.peak)
        return v
    def add(self,s,side,q,p,cash_limit=None):
        # The unused part of the common wallet remains unavailable to this order.
        reserve=0. if cash_limit is None else max(0.,self.cash-max(0.,cash_limit))
        self.cash-=reserve
        try:return self.call(s,'add',side,q,p)
        finally:self.cash+=reserve


def allocations(returns,method):
    """Rows are aligned daily returns ending strictly before the decision."""
    x=np.asarray(returns,dtype=float);n=x.shape[1]
    if n==1:return np.ones(1),1.
    if method=='equal':return np.full(n,1/n),1.
    if method!='inverse-vol-corr' or x.shape[0]<2:raise ValueError('Invalid allocation')
    cov=np.cov(x,rowvar=False);vol=np.sqrt(np.diag(cov))
    if not np.isfinite(cov).all() or np.any(vol<=0):raise ValueError('Invalid volatility')
    w=1/vol;w/=w.sum();corr=np.clip(cov/np.outer(vol,vol),0,1);np.fill_diagonal(corr,1.)
    # No diversification credit for negative correlations; reduce positive-correlation risk.
    risk=w*vol;scale=min(1.,math.sqrt(float(risk@risk)/float(risk@corr@risk)))
    return w,scale


def prepare(paths,periods):
    markets={};end=max(ms(p[2]) for p in periods)
    for s,path in paths.items():
        trade,mark,fund,digest,rules,tick,costs=load_asset(path,s);first=int(trade[0,0]);j=(end-first)//BAR
        if j>=len(trade):raise ValueError('Missing terminal bar')
        states,_,_=forecasts(trade[:j]);cross=daily_signals(trade[:j,:6])['cross50_200'];levels=turtle.daily_levels(trade[:j])
        rows=[(int(trade[k,0]),*map(float,trade[k,1:5]),*map(float,mark[k,1:5]),fund.get(int(trade[k,0]))) for k in range(j+1)]
        with turtle_tick(tick):winners=turtle.shadow_winners(rows[:j],levels)
        closes=trade[95:j:96,4];returns=closes[1:]/closes[:-1]-1
        markets[s]=dict(first=first,rows=rows,states=states,cross=cross,levels=levels,winners=winners,tick=tick,costs=costs,returns=returns,sha=digest)
    if len({m['first'] for m in markets.values()})!=1:raise ValueError('Unaligned histories')
    return markets


def plan_weights(markets,basket,method,lo,hi):
    first=markets[basket[0]]['first'];out={}
    for t in range(lo,hi,DAY):
        i=(t-first)//DAY-1
        if i<35:raise ValueError('Insufficient covariance warmup')
        x=np.column_stack([markets[s]['returns'][i-35:i] for s in basket]);w,scale=allocations(x,method)
        out[t]=({s:float(v) for s,v in zip(basket,w)},scale)
    return out


def simulate(markets,basket,lo,hi,cfg,method,case,initial,weights=None):
    basket=tuple(basket);first=markets[basket[0]]['first'];i,j=(lo-first)//BAR,(hi-first)//BAR
    if not 0<=i<j or lo%DAY or hi%DAY:raise ValueError('Invalid period')
    family,strategy,mode,*params=cfg
    costs={s:markets[s]['costs'][case] for s in basket};w=Wallet(costs,initial,2 if family=='daily' else 5)
    weights=weights if weights is not None else plan_weights(markets,basket,method,lo,hi)
    locked={s:False for s in basket};signs={s:0 for s in basket};prev={s:markets[s]['rows'][i][1] for s in basket}
    campaign={s:[0,0.,0.,0.,0.] for s in basket} # count, N, unit qty, last fill, stop
    daily=[];expos=[];corr=[];skips=0;stops=channels=0;minimum_cash=w.cash
    def exit_at(s,p):w.call(s,'reduce',w.a[s].qty,p)
    def adverse(s,row,lv,stop,channel=True,entry_open=None):
        nonlocal stops,channels
        t,o,h,l,c,mo,mh,ml,mc,rate=row;a=w.a[s]
        if not a.side:return False
        side=a.side
        if a.liquidation(ml if side==1 else mh):return True
        with turtle_tick(markets[s]['tick']):ch=lv.exit(strategy,side)
        effective=(max(stop,ch) if side==1 else min(stop,ch)) if channel else stop
        p=turtle.stop_fill(side,effective,o if entry_open is None else entry_open,h,l)
        if p is None:return False
        exit_at(s,p)
        if effective==stop:stops+=1
        else:channels+=1
        return True
    for k in range(i,j):
        rows={s:markets[s]['rows'][k] for s in basket};t=rows[basket[0]][0]
        op={s:rows[s][1] for s in basket};cl={s:rows[s][4] for s in basket}
        had={s:bool(w.a[s].side) for s in basket};blocked={s:False for s in basket}
        for s in basket:
            row=rows[s];a=w.a[s];mo=row[5];rate=row[9]
            if a.liquidation(mo):blocked[s]=locked[s]=True
            if a.side and rate is not None:
                w.call(s,'historical_fund',mo,rate,SURCHARGE if case=='stress' else 0.)
                if a.liquidation(mo):blocked[s]=locked[s]=True
        eq=w.mark(op)
        alloc,scale=weights[t-t%DAY]
        if family=='daily' and t%DAY==0:
            policy=params[0];goals={};direction={}
            # All targets computed from the same pre-trade equity and closed daily features.
            for s in basket:
                m=markets[s];raw=target_signal(strategy,m['states'][t],m['cross'][t],mode);side=(raw>0)-(raw<0)
                if side!=signs[s]:locked[s]=False
                signs[s]=side;direction[s]=side
                target=risk_target(raw,eq,w.peak,initial,policy)*alloc[s]*scale
                goals[s]=0 if locked[s] else units(abs(target)*eq/(op[s]*(1+costs[s].slip)),costs[s].qty_step)
            for s in basket:
                a=w.a[s];goal=goals[s];step=costs[s].qty_step
                if a.side and a.side!=direction[s]:exit_at(s,op[s])
                current=units(a.qty,step)
                if current>goal:w.call(s,'reduce',(current-goal)*step,op[s])
            for s in basket:
                a=w.a[s];step=costs[s].qty_step;current=units(a.qty,step);goal=goals[s]
                if goal>current and (not current or goal-current>.1*goal):
                    if not w.add(s,direction[s],(goal-current)*step,op[s]):skips+=1
                if a.liquidation(rows[s][5]):locked[s]=True
            w.mark(op)
        if family=='turtle':
            risk,mx=params
            # Known opening gaps can release cash before any intrabar entries.
            for s in basket:
                a=w.a[s];lv=markets[s]['levels'][t-t%DAY]
                if not a.side:continue
                with turtle_tick(markets[s]['tick']):ch=lv.exit(strategy,a.side)
                stop=campaign[s][4];eff=max(stop,ch) if a.side==1 else min(stop,ch)
                if (a.side==1 and op[s]<=eff) or (a.side==-1 and op[s]>=eff):
                    exit_at(s,op[s]);blocked[s]=True
                    if eff==stop:stops+=1
                    else:channels+=1
            eq=w.mark(op);budget=w.cash;gross_budget=max(0.,2*eq-w.gross(op))
            # Existing positions face adverse extrema before new/add orders. Their intrabar
            # proceeds do NOT enlarge the current bar's entry cash or exposure budget.
            bad={s:rows[s][3] if w.a[s].side==1 else rows[s][2] if w.a[s].side==-1 else op[s] for s in basket};w.mark(bad,True)
            for s in basket:
                if w.a[s].side and adverse(s,rows[s],markets[s]['levels'][t-t%DAY],campaign[s][4]):blocked[s]=True
            for s in basket:
                a=w.a[s];m=markets[s];row=rows[s];_,o,h,l,c,mo,mh,ml,mc,rate=row;lv=m['levels'][t-t%DAY];count,n0,q0,last,stop=campaign[s]
                if blocked[s]:continue
                side=0;p=0.;q=0.;new=not had[s] and not a.side
                if new:
                    days=55 if strategy=='s2' or (strategy=='s1-filtered' and m['winners'][t]) else 20
                    with turtle_tick(m['tick']):hit=turtle.breakout(o,h,l,prev[s],lv,days,t%DAY==0,mode)
                    if hit:
                        side,p=hit;n0=lv.n;q0=turtle.unit_qty(eq*alloc[s]*scale,n0,risk,costs[s].qty_step);q=q0
                elif had[s] and a.side and count<mx:
                    trigger=last+a.side*.5*n0
                    if (a.side==1 and h>=trigger) or (a.side==-1 and l<=trigger):side=a.side;p=max(o,trigger) if side==1 else min(o,trigger);q=q0
                if side:
                    fill=p*(1+costs[s].slip);step=costs[s].qty_step
                    cap=max(0.,min(gross_budget,2*eq*alloc[s]*scale-a.qty*fill));q=min(q,units(cap/fill,step)*step)
                    before=w.cash;old=a.qty
                    if q>0 and w.add(s,side,q,p,budget):
                        budget=max(0.,budget-max(0.,before-w.cash));gross_budget=max(0.,gross_budget-(a.qty-old)*fill)
                        last=p*(1+side*costs[s].slip);candidate=last-side*2*n0;stop=candidate if new else max(stop,candidate) if side==1 else min(stop,candidate)
                        campaign[s]=[1 if new else count+1,n0,q0,last,stop]
                        bad={z:rows[z][3] if w.a[z].side==1 else rows[z][2] if w.a[z].side==-1 else op[z] for z in basket};w.mark(bad,True)
                        adverse(s,row,lv,stop,False,p)
                    else:skips+=1
        else:
            bad={s:rows[s][3] if w.a[s].side==1 else rows[s][2] if w.a[s].side==-1 else op[s] for s in basket};w.mark(bad,True)
            for s in basket:
                a=w.a[s];row=rows[s]
                if a.side and a.liquidation(row[7] if a.side==1 else row[6]):locked[s]=True
        w.mark(cl);minimum_cash=min(minimum_cash,w.cash)
        if t%DAY==0:expos.append(w.gross(cl)/max(w.net(cl),1e-12));corr.append(scale)
        if (t+BAR)%DAY==0:daily.append([t+BAR,float(w.net(cl))])
        prev=cl
    final_prices={s:markets[s]['rows'][j][1] for s in basket}
    for s in basket:w.a[s].liquidation(markets[s]['rows'][j][5])
    final=float(w.mark(final_prices));daily[-1][1]=final
    sumk=lambda k:sum(getattr(a,k) for a in w.a.values())
    return dict(finalUSDT=final,returnPct=100*(final/initial-1),maxDrawdownPct=100*w.dd,minEquity=w.minimum,minFreeCash=minimum_cash,liquidations=sumk('liquidations'),opens=sumk('opens'),fills=sum(sumk(k) for k in ('opens','closes','adds','reductions')),feesPaid=sumk('fees'),fundingNetPaid=sumk('funding'),slippageUSDT=sumk('slippage'),skippedOrders=skips,stopExits=stops,channelExits=channels,meanCorrelationScale=float(np.mean(corr)),maxSampledGrossExposure=float(max(expos)),dailyEquity=daily,byAsset={s:{k:getattr(a,k) for k in ('opens','closes','adds','reductions','liquidations','fees','funding')} for s,a in w.a.items()},**daily_stats(daily,initial))


def summarize(report):
    def key(r):return (tuple(r['basket']),r['allocation'],r['initialUSDT'],tuple(r['config']))
    def good(r):return bool(r['opens'] and not r['liquidations'] and r['returnPct']>0)
    def primary(r):return good(r) and r['maxDrawdownPct']<=30 and r['fills']>=20
    index={name:{(key(r),r['case']):r for r in rr} for name,rr in report['periods'].items()}
    groups=[];pairs=[]
    for k,case in index['continuous']:
        if case!='base':continue
        a,b=(index['continuous'][(k,c)] for c in ('base','stress'))
        row=dict(basket=list(k[0]),allocation=k[1],initialUSDT=k[2],config=list(k[3]),positiveBoth=good(a) and good(b),primaryBoth=primary(a) and primary(b),allPeriodsBoth=all(good(idx[(k,c)]) for idx in index.values() for c in ('base','stress')),periods={name:{c:{f:idx[(k,c)][f] for f in ('finalUSDT','returnPct','maxDrawdownPct','opens','fills','liquidations')} for c in ('base','stress')} for name,idx in index.items()})
        pairs.append(row)
    for basket,method,initial in sorted({(tuple(r['basket']),r['allocation'],r['initialUSDT']) for r in pairs}):
        g=[r for r in pairs if (tuple(r['basket']),r['allocation'],r['initialUSDT'])==(basket,method,initial)]
        groups.append(dict(basket=list(basket),allocation=method,initialUSDT=initial,configs=len(g),positiveBoth=sum(r['positiveBoth'] for r in g),primaryBoth=sum(r['primaryBoth'] for r in g),allPeriodsBoth=sum(r['allPeriodsBoth'] for r in g),bothFilters=sum(r['primaryBoth'] and r['allPeriodsBoth'] for r in g)))
    return dict(version=VERSION,complete=True,totalRuns=report['totalRuns'],inputHashes=report['inputHashes'],groups=groups,pairs=pairs,prospectiveApproved=[])


def run(paths,out=OUT,periods=PERIODS):
    markets=prepare(paths,periods);results={};controls={};configs=list(configurations())
    for name,start,end in periods:
        lo,hi=ms(start),ms(end);rr=[];controls[name]=[]
        first=markets[SYMBOLS[0]]['first'];i,j=(lo-first)//BAR,(hi-first)//BAR
        for basket in BASKETS:
            # Unlevered equal-weight price proxy, no costs/funding; fixed starting quantities.
            opens={s:markets[s]['rows'][i][1] for s in basket}
            daily=[[markets[basket[0]]['rows'][k][0]+BAR,float(np.mean([markets[s]['rows'][k][4]/opens[s] for s in basket]))] for k in range(i+95,j,96)]
            daily[-1][1]=float(np.mean([markets[s]['rows'][j][1]/opens[s] for s in basket]))
            controls[name].append(dict(basket=list(basket),priceHoldDailyMultiple=daily,cashMultiple=1.))
        for basket in BASKETS:
            for method in ('equal','inverse-vol-corr') if len(basket)>1 else ('equal',):
                weights=plan_weights(markets,basket,method,lo,hi)
                for initial in CAPITALS:
                    group=[]
                    for cfg in configs:
                        for case in ('base','stress'):
                            r=simulate(markets,basket,lo,hi,cfg,method,case,initial,weights);group.append(dict(basket=list(basket),allocation=method,initialUSDT=initial,config=list(cfg),case=case,**r))
                    rr.extend(group);b=group[::2];s=group[1::2];good=lambda x:x['opens']>0 and x['liquidations']==0 and x['returnPct']>0
                    print(name,'+'.join(basket),method,initial,'active/profit/no liq both',sum(good(x) and good(y) for x,y in zip(b,s)),flush=True)
                    for x,y in sorted(zip(b,s),key=lambda ab:min(z['returnPct'] for z in ab),reverse=True)[:2]:print(x['config'],'base/stress',round(x['finalUSDT'],2),round(y['finalUSDT'],2),'DD',round(max(x['maxDrawdownPct'],y['maxDrawdownPct']),2),'liq',x['liquidations'],y['liquidations'],flush=True)
        results[name]=rr
        # Separate checkpoint; never masquerades as a completed report.
        atomic(out.with_suffix('.partial.json'),dict(version=VERSION,complete=False,periods=results))
    report=dict(version=VERSION,complete=True,scope='shared cash; separate isolated margin per symbol; exploratory',inputHashes={s:m['sha'] for s,m in markets.items()},historicalRulesVerified=False,controls=controls,periods=results,totalRuns=sum(map(len,results.values())),prospectiveApproved=[])
    atomic(out,report);atomic(out.with_suffix('.summary.json'),summarize(report));out.with_suffix('.partial.json').unlink(missing_ok=True);print('Saved',out,report['totalRuns'],flush=True);return report

if __name__=='__main__':
    p=argparse.ArgumentParser(description=__doc__);p.add_argument('--data',type=Path,default=ROOT);p.add_argument('--btc',type=Path,default=BTC);p.add_argument('--out',type=Path,default=OUT);a=p.parse_args();a.out.parent.mkdir(parents=True,exist_ok=True);run({s:dataset_path(s,a.data,a.btc) for s in SYMBOLS},a.out)
