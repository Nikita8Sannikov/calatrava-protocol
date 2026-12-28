"""Offline v0.27: fixed two-sleeve EMA hypothesis, development/validation only."""
from __future__ import annotations
import argparse
import json
import math
from pathlib import Path

import pandas as pd
from catboost_regime import read_daily, make_features
from catboost_backtest import (Account, target, prices_for, ms, FOLDS, BAR, DAY,
                              INITIAL_BTC, MIN_ORDER, HALF_SPREAD, FEE, SLIPPAGE)

CANDIDATE = 'adaptiveTwoSleeves'
SLEEVES = ('crossEMA50_200', 'priceEMA50Band')
CONTROLS = (*SLEEVES, 'volatilityEMA50', 'holdBTC', 'holdUSDT')


class Strategy:
    def __init__(self, signals, price):
        self.signals = tuple(signals)
        self.accounts = [Account(btc=INITIAL_BTC/len(signals), peak=INITIAL_BTC*price/len(signals),
                                 peak_btc=INITIAL_BTC/len(signals)) for _ in signals]
        self.initial = INITIAL_BTC*price
        self.peak, self.peak_btc = self.initial, INITIAL_BTC
        self.dd = self.dd_btc = self.exposure = 0.
        self.samples = 0
        self.levels = {'0':0, '1':0, '2':0}

    def totals(self, price):
        btc = sum(a.btc for a in self.accounts)
        cash = sum(a.cash for a in self.accounts)
        return btc, cash, cash+btc*price

    def mark(self, price):
        _, _, v = self.totals(price)
        self.peak = max(self.peak,v)
        self.peak_btc = max(self.peak_btc,v/price)
        self.dd = max(self.dd,100*(1-v/self.peak))
        self.dd_btc = max(self.dd_btc,100*(1-v/price/self.peak_btc))
        return v

    def decide(self, row, price, first):
        for name,a in zip(self.signals,self.accounts):
            a.target = target(name,row,None,a.target)
            if name == 'holdBTC' or (name == 'holdUSDT' and not first): continue
            if a.target and a.cash >= MIN_ORDER:
                a.execute(True,price)
            elif not a.target and a.btc > 0:
                filled = a.execute(False,price)
                if name == 'holdUSDT' and not filled:
                    raise ValueError('Initial benchmark conversion failed')
            # Mark aggregate after each fill, not the sum of sleeve drawdowns.
            self.mark(price)
        if len(self.accounts)==2:
            self.levels[str(sum(a.target for a in self.accounts))] += 1

    def observe(self, price):
        btc,_,v = self.totals(price)
        self.exposure += btc*price/v
        self.samples += 1

    def result(self,name,price):
        btc,cash,v = self.totals(price)
        return dict(name=name, finalUSDT=v, returnUSDTpct=100*(v/self.initial-1),
                    finalSats=v/price*1e8, returnBTCpct=100*(v/price/INITIAL_BTC-1),
                    maxDrawdownUSDTpct=self.dd, maxDrawdownBTCpct=self.dd_btc,
                    buys=sum(a.buys for a in self.accounts), sells=sum(a.sells for a in self.accounts),
                    feesUSDT=sum(a.fees for a in self.accounts), slippageUSDT=sum(a.slippage for a in self.accounts),
                    skips=sum(a.skips for a in self.accounts), avgBTCExposurePct=100*self.exposure/self.samples,
                    cashUSDT=cash, btc=btc, targetSleeveDays=self.levels if len(self.accounts)==2 else None)


def simulate(rows,features,start,stop):
    lo,hi=ms(start),ms(stop)
    if lo%DAY or hi%DAY or hi<=lo: raise ValueError('Invalid UTC range')
    bars=[(t,p) for t,p in rows if lo<=t<=hi]
    if len(bars)!=(hi-lo)//BAR+1 or any(t!=lo+i*BAR or not math.isfinite(p) or p<=0 for i,(t,p) in enumerate(bars)):
        raise ValueError('Invalid aligned 15m history')
    strategies={n:Strategy((n,),bars[0][1]) for n in CONTROLS}
    strategies[CANDIDATE]=Strategy(SLEEVES,bars[0][1])
    for t,p in bars:
        for s in strategies.values(): s.mark(p)
        if t==hi: break
        if t%DAY==0:
            row=features.loc[pd.to_datetime(t,unit='ms',utc=True)]
            for s in strategies.values(): s.decide(row,p,t==lo)
        for s in strategies.values(): s.observe(p)
    results=[s.result(n,bars[-1][1]) for n,s in strategies.items()]
    return dict(start=str(start),end_exclusive=str(stop),initialUSDT=INITIAL_BTC*bars[0][1],
                bars=len(bars)-1,results=sorted(results,key=lambda r:r['finalUSDT'],reverse=True))


def run(input_path,out):
    daily,digest=read_daily(input_path)
    features=make_features(daily)
    rows=prices_for(input_path)
    periods={name:simulate(rows,features,start,stop) for name,start,stop in FOLDS}
    report=dict(version='adaptive-two-sleeves-v1',research_only=True,final_period_evaluated=False,
                input_btc_dev_valid_sha256=digest,assumptions=dict(initialBTC=INITIAL_BTC,fee=FEE,
                slippage=SLIPPAGE,halfSpread=HALF_SPREAD,minOrder=MIN_ORDER,
                rule='equal initial BTC sleeves; EMA50/200 and price EMA50 +/-2%; no transfers or rebalancing',
                marks='15m opens and after each fill; independent periods; no terminal trade'),periods=periods)
    out.parent.mkdir(parents=True,exist_ok=True)
    out.write_text(json.dumps(report,indent=2,allow_nan=False)+'\n')
    for n,p in periods.items():
        print(f"\n{n} | initial {p['initialUSDT']:.4f} USDT")
        print(f"{'strategy':22} {'USDT':>9} {'USDT%':>9} {'BTC%':>9} {'DD%':>9} {'buy/sell':>10} {'fees':>9} {'exposure%':>10}")
        for a in p['results']:
            print(f"{a['name']:22} {a['finalUSDT']:9.4f} {a['returnUSDTpct']:9.2f} {a['returnBTCpct']:9.2f} {a['maxDrawdownUSDTpct']:9.2f} {str(a['buys'])+'/'+str(a['sells']):>10} {a['feesUSDT']:9.4f} {a['avgBTCExposurePct']:10.2f}")
        print('Candidate target sleeves by day:',next(a['targetSleeveDays'] for a in p['results'] if a['name']==CANDIDATE))
    print('Saved',out)
    return report


if __name__=='__main__':
    p=argparse.ArgumentParser(description=__doc__)
    p.add_argument('--input',type=Path,default=Path('backtests/research-candles.json'))
    p.add_argument('--out',type=Path,default=Path('backtests/adaptive-two-sleeves-v1.json'))
    a=p.parse_args();run(a.input,a.out)
