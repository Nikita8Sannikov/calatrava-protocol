"""Offline daily equity instrumentation of frozen v0.2. No order/network calls.
The simulator below is copied from v0.2 with daily equity recording only.
"""
from futures_historical import HistoricalAccount, CASES, SURCHARGE, START, BAR, DAY, FUND, load, ms, PERIODS, daily_signals
import math

def simulate_daily(rows,terminal,states,mode,lev,fraction,case,*,cost=None):
    """rows: t,trade O/H/L/C, mark O/H/L/C, rate-or-None.
    terminal: trade open, mark open. End excludes funding and orders.
    """
    if case not in CASES: raise ValueError('Unknown scenario')
    if not rows: raise ValueError('Empty period')
    a=HistoricalAccount(lev,fraction,cost or CASES[case]); first=rows[0][0]
    daily=[]; prev=None; locked=False; peak_dd_time=0; peak_time=first; underwater=False; exposure_bars=0
    def observed(p,t,hit=False):
        nonlocal peak_dd_time,peak_time,underwater
        equity=a.net(p)
        if equity>=a.peak:
            if underwater: peak_dd_time=max(peak_dd_time,t-peak_time)
            peak_time=t; underwater=False
        else:
            underwater=True; peak_dd_time=max(peak_dd_time,t-peak_time)
        a.mark(p,t,hit)
    for t,o,h,l,c,mo,mh,ml,mc,rate in rows:
        if a.liquidation(mo): locked=True
        if a.side:
            if case=='bridge' and t%FUND==0: a.bridge_fund(o)
            elif case!='bridge' and rate is not None: a.historical_fund(mo,rate,SURCHARGE if case=='stress' else 0)
            if a.liquidation(mo): locked=True
        observed(o,t,True)
        if t%DAY==0 or prev is None:
            signal=states[t-t%DAY]
            if prev is not None and signal!=prev: locked=False
            prev=signal; want=1 if signal==1 else (-1 if mode=='long-short' else 0)
            if a.side and a.side!=want: a.close(o)
            if not a.side and want and not locked: a.open(want,o)
            if a.liquidation(mo): locked=True
            observed(o,t,True)
        if a.side:
            exposure_bars+=1
            # Liquidation only on mark extrema. Trade extrema estimate exit
            # equity for drawdown; mark/trade intrabar ordering is unknown.
            adverse=l if a.side==1 else h
            if a.liquidation(ml if a.side==1 else mh): locked=True
            observed(adverse,t)
        observed(c,t+BAR,True)
        if (t+BAR)%DAY==0: daily.append([int(t+BAR),float(a.net(c))])
    end=rows[-1][0]+BAR; trade_open,mark_open=terminal
    a.liquidation(mark_open); observed(trade_open,end,True)
    final=a.net(trade_open); elapsed=None if a.first6x is None else (a.first6x-first)/DAY
    if not daily or daily[-1][0]!=end: raise ValueError("Expected whole UTC days")
    daily[-1][1]=float(final)
    return dict(dailyEquity=daily,finalUSDT=final,returnPct=100*(final/START-1),maxDrawdownPct=100*a.dd,
        minEquity=a.min_equity,liquidations=a.liquidations,opens=a.opens,closes=a.closes,
        fills=a.opens+a.closes,skips=a.skips,skipQty=a.skip_qty,skipMinNotional=a.skip_min_notional,
        feesPaid=a.fees,fundingNetPaid=a.funding,fundingDebits=a.funding_debit,
        fundingCredits=a.funding_credit,fundingEvents=a.funding_events,liquidatedMargin=a.liq_loss,
        first6xDays=elapsed,reached300Within7d=elapsed is not None and elapsed<=7,
        reached300Within30d=elapsed is not None and elapsed<=30,endPosition=a.side,
        observedTimeUnderPeakDays=peak_dd_time/DAY,exposureBarFraction=exposure_bars/len(rows),
        lost25pct=a.min_equity<=.75*START,lost50pct=a.min_equity<=.5*START,lost90pct=a.min_equity<=.1*START)


def replay(report, path):
    trade,mark,funding,digest,_=load(path)
    if digest!=report['input_sha256']: raise ValueError('v0.2 dataset hash mismatch')
    first=int(trade[0,0]); i=(ms(PERIODS[-1][1])-first)//BAR; j=(ms(PERIODS[-1][2])-first)//BAR
    signals=daily_signals(trade[:j,:6]); rows=[(int(trade[k,0]),*map(float,trade[k,1:5]),*map(float,mark[k,1:5]),funding.get(int(trade[k,0]))) for k in range(i,j)]
    terminal=(float(trade[j,1]),float(mark[j,1])); result=[]
    for case in ('base','stress'):
        for idx,r in enumerate(report['periods']['continuous']['results'][case]):
            a=simulate_daily(rows,terminal,signals[r['strategy']],r['mode'],r['leverage'],r['marginFraction'],case)
            for field in ('finalUSDT','maxDrawdownPct','opens','fills','liquidations','fundingNetPaid','feesPaid'):
                if not math.isclose(a[field],r[field],rel_tol=1e-9,abs_tol=1e-8): raise ValueError(f'v0.2 replay mismatch {field}: {r} vs {a[field]}')
            result.append(dict(r,case=case,profile='frozen',initialUSDT=report['initialUSDT'],dailyEquity=a['dailyEquity']))
            if (idx+1)%20==0: print('v0.2 daily replay',case,idx+1,flush=True)
    # No-cost perpetual price reference, not an executable spot/futures strategy.
    dates=[t for t,_ in result[0]['dailyEquity']]; equity=[float(trade[(t-first)//BAR-1,4]) for t in dates]; equity[-1]=terminal[0]
    return result, [float(trade[i,1])]+equity
