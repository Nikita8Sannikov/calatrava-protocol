"""Offline v0.2: BTCUSDT perpetual trade/mark OHLC and observed funding.
No credentials, orders, or network access. v0.1 is kept intact.
"""
from __future__ import annotations
import argparse, hashlib, json, math
from dataclasses import asdict, replace
from pathlib import Path
import numpy as np
from futures_backtest import (Account, Costs, SCENARIOS, START, BAR, DAY, FUND,
                              LEV, FRACTIONS, PERIODS, daily_signals, ms)

# Keep the frozen v0.1 contract assumptions to isolate the data change.
# Stress adds a hypothetical 2 bps debit at each observed funding event;
# not a claim about historical exchange rates.
CASES = {'bridge': SCENARIOS['base'],
         'base': replace(SCENARIOS['base'], funding=0),
         'stress': replace(SCENARIOS['stress'], funding=0, adverse_funding=False)}
SURCHARGE = .0002


def validate_bars(raw, start, end, width):
    a = np.asarray(raw, dtype=float)
    n = (end-start)//BAR
    if a.shape != (n,width) or not np.isfinite(a).all():
        raise ValueError('Invalid candle shape or nonfinite values')
    if not np.array_equal(a[:,0], np.arange(start,end,BAR,dtype=np.int64)):
        raise ValueError('Candle gap, duplicate, or timestamp mismatch')
    o,h,l,c = a[:,1:5].T
    if np.any(a[:,1:5]<=0) or np.any(h<np.maximum(o,c)) or np.any(l>np.minimum(o,c)) or np.any(a[:,5:]<0):
        raise ValueError('Invalid OHLCV')
    return a


def validate_funding(events,start,end):
    if not events: raise ValueError('Empty funding history')
    last=None; out={}
    for t,rate in events:
        if type(t) is not int or not start<=t<end or t%BAR or not math.isfinite(rate):
            raise ValueError('Invalid or non-bar-aligned funding event')
        if last is not None and (t<=last or t-last>FUND):
            raise ValueError('Funding duplicate, order or gap >8 hours')
        out[t]=float(rate); last=t
    if next(iter(out))-start>=FUND or end-last>FUND:
        raise ValueError('Funding boundary coverage missing')
    return out


def load(path):
    raw=path.read_bytes(); digest=hashlib.sha256(raw).hexdigest(); d=json.loads(raw)
    if (d.get('version'),d.get('category'),d.get('symbol'),d.get('intervalMs'))!=(1,'linear','BTCUSDT',BAR):
        raise ValueError('Expected Bybit BTCUSDT 15m dataset v1')
    start,end=d['start'],d['endExclusive']
    terminal=ms(PERIODS[-1][2]); required=ms(PERIODS[0][1])-200*DAY
    if type(start) is not int or type(end) is not int or start%DAY or end%BAR or start>required or end<terminal+BAR:
        raise ValueError('Insufficient warmup/terminal coverage')
    if d.get('fundingGapsOver8h'): raise ValueError('Funding gaps flagged by downloader')
    trade=validate_bars(d['trade'],start,end,7)
    mark=validate_bars(d['mark'],start,end,5)
    funding=validate_funding(d['funding'],start,end)
    return trade,mark,funding,digest,d.get('rulesSnapshot',{})


class HistoricalAccount(Account):
    def __init__(self,*args,**kwargs):
        super().__init__(*args,**kwargs)
        self.funding_debit=0.; self.funding_credit=0.; self.funding_events=0
        self.skip_min_notional=0; self.skip_qty=0
    def open(self,side,p):
        fill=p*(1+side*self.c.slip)
        unit=fill*(1/self.lev+2*self.c.fee*(1+self.c.slip))
        qty=math.floor(self.cash*self.fraction/unit/self.c.qty_step+1e-10)*self.c.qty_step
        ok=super().open(side,p)
        if not ok:
            if qty<=0: self.skip_qty+=1
            else: self.skip_min_notional+=1
        return ok
    def historical_fund(self,mark,rate,surcharge=0):
        # Bybit debits available balance first, then isolated position margin.
        # Credit is modeled as available cash. Funding settlement mark is
        # approximated by the opening mark of this 15m bar.
        amount=self.qty*mark*(self.side*rate+surcharge)
        self.funding+=amount; self.funding_events+=1
        if amount>0:
            self.funding_debit+=amount
            paid=min(self.cash,amount); self.cash-=paid; self.margin-=amount-paid
        else:
            self.funding_credit-=amount; self.cash-=amount
    def bridge_fund(self,trade):
        before=self.funding; self.fund(trade); amount=self.funding-before
        self.funding_events+=1; self.funding_debit+=max(0,amount); self.funding_credit+=max(0,-amount)


def simulate_historical(rows,terminal,states,mode,lev,fraction,case,*,cost=None):
    """rows: t,trade O/H/L/C, mark O/H/L/C, rate-or-None.
    terminal: trade open, mark open. End excludes funding and orders.
    """
    if case not in CASES: raise ValueError('Unknown scenario')
    if not rows: raise ValueError('Empty period')
    a=HistoricalAccount(lev,fraction,cost or CASES[case]); first=rows[0][0]
    prev=None; locked=False; peak_dd_time=0; peak_time=first; underwater=False; exposure_bars=0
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
    end=rows[-1][0]+BAR; trade_open,mark_open=terminal
    a.liquidation(mark_open); observed(trade_open,end,True)
    final=a.net(trade_open); elapsed=None if a.first6x is None else (a.first6x-first)/DAY
    return dict(finalUSDT=final,returnPct=100*(final/START-1),maxDrawdownPct=100*a.dd,
        minEquity=a.min_equity,liquidations=a.liquidations,opens=a.opens,closes=a.closes,
        fills=a.opens+a.closes,skips=a.skips,skipQty=a.skip_qty,skipMinNotional=a.skip_min_notional,
        feesPaid=a.fees,fundingNetPaid=a.funding,fundingDebits=a.funding_debit,
        fundingCredits=a.funding_credit,fundingEvents=a.funding_events,liquidatedMargin=a.liq_loss,
        first6xDays=elapsed,reached300Within7d=elapsed is not None and elapsed<=7,
        reached300Within30d=elapsed is not None and elapsed<=30,endPosition=a.side,
        observedTimeUnderPeakDays=peak_dd_time/DAY,exposureBarFraction=exposure_bars/len(rows),
        lost25pct=a.min_equity<=.75*START,lost50pct=a.min_equity<=.5*START,lost90pct=a.min_equity<=.1*START)


def run(path,out,cases=('bridge','base','stress')):
    trade,mark,funding,digest,rules=load(path); first=int(trade[0,0]); terminal=ms(PERIODS[-1][2]); j0=(terminal-first)//BAR
    # Drop terminal and later candles from features. The terminal open is
    # valuation only, exactly as in v0.1. Use perpetual trade closes for signals.
    signals=daily_signals(trade[:j0,:6]); data={}
    print('Frozen v0.1 lot/minimum/MM assumptions; observed exchange rules are metadata only.',flush=True)
    print('Current lot snapshot:',rules.get('instrument',{}).get('lotSizeFilter'),flush=True)
    for name,lo,hi in PERIODS:
        start,end=ms(lo),ms(hi); i,j=(start-first)//BAR,(end-first)//BAR
        if i<0 or j>=len(trade) or i>=j: raise ValueError('Missing period '+name)
        rows=[]
        for k in range(i,j):
            t=int(trade[k,0]); rows.append((t,*map(float,trade[k,1:5]),*map(float,mark[k,1:5]),funding.get(t)))
        terminal_pair=(float(trade[j,1]),float(mark[j,1])); result={}
        for case in cases:
            rr=[]
            for strategy,states in signals.items():
                if any(t not in states for t in range(start,end,DAY)): raise ValueError('Missing daily EMA warmup '+strategy)
                for mode in ('long-flat','long-short'):
                    for lev in LEV:
                        for f in FRACTIONS:
                            rr.append(dict(strategy=strategy,mode=mode,leverage=lev,marginFraction=f,
                                **simulate_historical(rows,terminal_pair,states,mode,lev,f,case)))
            result[case]=rr; print(name,case,'configs',len(rr),'no entries',sum(x['opens']==0 for x in rr),
                'any liquidation',sum(x['liquidations']>0 for x in rr),'hit $300 in 7d',sum(x['reached300Within7d'] for x in rr),
                'in 30d',sum(x['reached300Within30d'] for x in rr),flush=True)
        data[name]={'cashControl':START,'perpetualPriceControlNoCosts':START*terminal_pair[0]/rows[0][1],'results':result}
        key=lambda x:(x['strategy'],x['mode'],x['leverage'],x['marginFraction'])
        base=result['base']; matched={c:{key(x):x for x in r} for c,r in result.items()}
        print('signal mode lev margin bridge$ base$ stress$ DD% liq stressLiq opens fills fundingNet$',flush=True)
        for r in sorted(base,key=lambda x:x['finalUSDT'],reverse=True)[:12]:
            b=matched.get('bridge',{}).get(key(r)); s=matched.get('stress',{}).get(key(r))
            print(f"{r['strategy']:12} {r['mode']:10} {r['leverage']:2}x {r['marginFraction']:4.0%} "
                f"{b['finalUSDT'] if b else float('nan'):9.2f} {r['finalUSDT']:9.2f} {s['finalUSDT'] if s else float('nan'):9.2f} "
                f"{r['maxDrawdownPct']:6.1f} {r['liquidations']:3} {s['liquidations'] if s else '-':>3} {r['opens']:4} {r['fills']:4} {r['fundingNetPaid']:9.2f}",flush=True)
        if 'stress' in matched:
            robust=[r for r in base if r['opens'] and not r['liquidations'] and not matched['stress'][key(r)]['liquidations'] and min(r['finalUSDT'],matched['stress'][key(r)]['finalUSDT'])>START]
            print('profitable in both with zero liquidations:',len(robust),flush=True)
    # Compare the same frozen config across all epochs, never independently
    # select a winner for each. Continuous overlaps the other epochs.
    common=[]
    if 'stress' in cases:
        indices={name:{case:{key(x):x for x in rows} for case,rows in d['results'].items()} for name,d in data.items()}
        for k in indices[next(iter(indices))]['base']:
            entries=[indices[name][case][k] for name in indices for case in ('base','stress')]
            if all(x['opens']>0 and x['liquidations']==0 and x['finalUSDT']>START for x in entries):
                common.append(dict(strategy=k[0],mode=k[1],leverage=k[2],marginFraction=k[3],
                    worstFinalUSDT=min(x['finalUSDT'] for x in entries),worstDrawdownPct=max(x['maxDrawdownPct'] for x in entries)))
        print('Same config profitable, active, zero liquidations in ALL periods and both scenarios:',len(common),flush=True)
    report={'version':'futures-historical-v02','input_sha256':digest,'initialUSDT':START,'historicalFunding':True,
        'historicalRulesVerified':False,'rulesSnapshot':rules,'scenarios':{k:asdict(CASES[k]) for k in cases},
        'stressFundingDebitPerEvent':SURCHARGE,'allPeriodsBothScenarios':common,'periods':data}
    out.parent.mkdir(parents=True,exist_ok=True); tmp=out.with_suffix(out.suffix+'.tmp'); tmp.write_text(json.dumps(report,indent=2,allow_nan=False)+'\n'); tmp.replace(out); print('Saved',out,flush=True)

if __name__=='__main__':
    p=argparse.ArgumentParser(description=__doc__); p.add_argument('--input',type=Path,default=Path('backtests/bybit-futures-v02/bybit-linear-btcusdt.json')); p.add_argument('--out',type=Path,default=Path('backtests/futures-historical-v02.json')); p.add_argument('--no-bridge',action='store_true'); a=p.parse_args(); run(a.input,a.out,('base','stress') if a.no_bridge else ('bridge','base','stress'))
