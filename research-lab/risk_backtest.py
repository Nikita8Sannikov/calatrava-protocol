"""v0.33: fixed combinations of position sizing, stop and daily reserve. Offline only."""
from __future__ import annotations
import argparse
import json
import math
from pathlib import Path
import pandas as pd
import adaptive_backtest as adaptive
import catboost_backtest as execution
import robustness_backtest as robustness
import exit_backtest as exits
import sizing_backtest as sizing

EMA = ('priceEMA50Band', 'volatilityEMA50')
STOP = .05
CAP = .80
SCENARIOS = sizing.SCENARIOS
# Frozen combinations, not a parameter search. Single-factor references use original classes.
COMBINATIONS = {
    'cap80': (False, False, CAP),
    'vol2+cap80': (True, False, CAP),
    'vol2+stop5': (True, True, 1.),
    'vol2+stop5+cap80': (True, True, CAP),
}

class RiskStrategy(adaptive.Strategy):
    def __init__(self, name, price, volatility, stop, cap):
        super().__init__((name,), price)
        if not math.isfinite(cap) or not 0 < cap <= 1:
            raise ValueError('Invalid allocation cap')
        self.volatility, self.stop, self.cap = volatility, stop, cap
        self.entry = price
        self.locked = self.pending = False
        self.risk_signals = self.risk_exits = self.risk_skips = 0
        self.cap_checks = self.cap_misses = 0
        self.target_sum = 0.
        self.target_days = 0

    def step(self, row, price, previous_close):
        a = self.accounts[0]
        if row is not None:
            a.target = execution.target(self.signals[0], row, None, a.target)
            if not a.target:
                self.locked = False
        # A stop is evaluated only on already closed candles. Initial BTC uses
        # the starting open as reference; subsequent adds use weighted opens.
        if self.stop and self.entry is not None and previous_close is not None and not self.pending:
            if previous_close <= self.entry * (1 - STOP):
                self.pending = True
                self.risk_signals += 1
        if self.pending:
            if a.execute(False, price):
                self.risk_exits += 1
                self.pending = False
                self.locked = a.target
                self.entry = None
                self.mark(price)
            else:
                self.risk_skips += 1
            return
        if row is None:
            return
        desired = sizing.allocation('vol2', row, a.target) if self.volatility else float(a.target)
        weight = 0. if self.locked else min(self.cap, desired)
        self.target_sum += weight
        self.target_days += 1
        before = a.btc
        equity = a.cash + before * price
        # Override the normal 10pp deadband for daily cap violations. Between
        # daily decisions market movements can change exposure. Minimum order
        # and rounding can prevent compliance even at a decision.
        exceeds = self.cap < 1 and before * price / equity > self.cap + 1e-9
        filled = sizing.rebalance(a, price, weight, deadband=0. if exceeds else sizing.BAND)
        if filled:
            if a.btc < 1e-8:
                self.entry = None
            elif a.btc > before:
                added = a.btc - before
                self.entry = price if self.entry is None else (before*self.entry + added*price)/a.btc
            # Partial sells do not change the remaining entry reference.
        self.mark(price)
        if self.cap < 1:
            self.cap_checks += 1
            actual = a.btc * price / (a.cash + a.btc * price)
            # Quantity precision can leave a tiny overage (one base step).
            if actual > self.cap + max(1e-9, 1e-8*price/(a.cash+a.btc*price)):
                self.cap_misses += 1

    def result(self, name, price):
        return {**super().result(name, price), 'riskSignals':self.risk_signals,
                'riskExits':self.risk_exits, 'riskSkips':self.risk_skips,
                'dailyCapChecks':self.cap_checks, 'dailyCapMisses':self.cap_misses,
                'reentryLocked':self.locked, 'pendingExit':self.pending,
                'avgDailyTargetPct':100*self.target_sum/max(1,self.target_days)}


def simulate(rows, features, start, stop):
    lo, hi = execution.ms(start), execution.ms(stop)
    bar, day = execution.BAR, execution.DAY
    bars = [(t,p,c) for t,p,c in rows if lo <= t <= hi]
    if (hi <= lo or lo % day or hi % day or len(bars) != (hi-lo)//bar+1
            or any(t != lo+i*bar or not math.isfinite(p) or p <= 0 or
                   (i > 0 and (c is None or not math.isfinite(c) or c <= 0))
                   for i,(t,p,c) in enumerate(bars))):
        raise ValueError('Invalid aligned history')
    initial = bars[0][1]
    controls = {n:adaptive.Strategy((n,), initial) for n in adaptive.CONTROLS}
    controls[adaptive.CANDIDATE] = adaptive.Strategy(adaptive.SLEEVES, initial)
    controls.update({f'{n}+vol2':sizing.SizedStrategy(n, initial, 'vol2') for n in EMA})
    candidates = {f'{n}+stop5':exits.ExitStrategy(n, initial, 'stop5') for n in EMA}
    candidates.update({f'{n}+{label}':RiskStrategy(n, initial, *params)
                       for n in EMA for label,params in COMBINATIONS.items()})
    strategies = {**controls, **candidates}
    for t,p,c in bars:
        for s in strategies.values(): s.mark(p)
        if t == hi: break
        row = features.loc[pd.to_datetime(t, unit='ms', utc=True)] if t % day == 0 else None
        if row is not None:
            for s in controls.values(): s.decide(row,p,t==lo)
        for s in candidates.values(): s.step(row,p,None if t==lo else c)
        for s in strategies.values(): s.observe(p)
    return {'start':start,'end_exclusive':stop,'initialUSDT':execution.INITIAL_BTC*initial,
            'bars':len(bars)-1,'results':sorted([s.result(n,bars[-1][1]) for n,s in strategies.items()],key=lambda x:x['finalUSDT'],reverse=True)}


def run(path, out):
    bars, features, digest = exits.load(path)
    results = {}
    for scenario,costs in SCENARIOS.items():
        with robustness.costs(costs):
            results[scenario] = {n:simulate(bars,features,a,b) for n,a,b in robustness.PERIODS}
        print('Completed',scenario,flush=True)
    report = dict(version='ema-risk-v1',research_only=True,input_sha256=digest,
                  combinations=COMBINATIONS,stop=STOP,cap=CAP,costs=SCENARIOS,results=results,
                  final_period_globally_untouched=False,
                  rules='Daily EMA/volatility allocation; daily 80% BTC cap attempt, not guaranteed; 5% previous-close stop vs weighted entry opens; no reentry until bear then bull; pending exit retries; one fill per open; no terminal trade')
    out.parent.mkdir(parents=True,exist_ok=True)
    tmp=out.with_suffix(out.suffix+'.tmp');tmp.write_text(json.dumps(report,indent=2,allow_nan=False)+'\n');tmp.replace(out)
    for period,r in results['base'].items():
        stress={x['name']:x for x in results['combined_stress'][period]['results']}
        baseline={x['name']:x for x in r['results']}
        print(f"\n{period} | initial {r['initialUSDT']:.4f} USDT")
        print(f"{'strategy':39} {'USDT':>9} {'USDT%':>9} {'DD%':>8} {'trades':>7} {'exits':>6} {'cap miss':>8} {'delta pp':>9} {'stress%':>9}")
        for x in r['results']:
            n=x['name']; parent=baseline[n.split('+')[0]]
            print(f"{n:39} {x['finalUSDT']:9.4f} {x['returnUSDTpct']:9.2f} {x['maxDrawdownUSDTpct']:8.2f} {x['buys']+x['sells']:7} {x.get('riskExits',0):6} {x.get('dailyCapMisses',0):8} {x['returnUSDTpct']-parent['returnUSDTpct']:9.2f} {stress[n]['returnUSDTpct']:9.2f}")
    print('Saved',out)
    return report

if __name__=='__main__':
    p=argparse.ArgumentParser(description=__doc__)
    p.add_argument('--input',type=Path,default=Path('backtests/research-candles.json'))
    p.add_argument('--out',type=Path,default=Path('backtests/ema-risk-v1.json'))
    a=p.parse_args();run(a.input,a.out)
