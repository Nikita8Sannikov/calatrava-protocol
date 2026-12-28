"""v0.31: fixed EMA exit overlays. Offline, closed 15m signals, next open execution."""
from __future__ import annotations
import argparse
import json
import math
from pathlib import Path
import pandas as pd
import adaptive_backtest as adaptive
import catboost_backtest as execution
import robustness_backtest as robustness

EMA = ('crossEMA50_200', 'priceEMA50Band', 'volatilityEMA50')
OVERLAYS = {'stop5': ('stop', .05), 'take10': ('take', .10), 'trail7': ('trail', .07)}
SCENARIOS = {k: robustness.SCENARIOS[k] for k in ('base', 'combined_stress')}


class ExitStrategy(adaptive.Strategy):
    def __init__(self, name, price, overlay):
        super().__init__((name,), price)
        self.kind, self.threshold = OVERLAYS[overlay]
        self.entry = self.high = price  # initial BTC valued at period starting open
        self.locked = False
        self.pending = False
        self.risk_exits = 0
        self.risk_signals = 0
        self.risk_skips = 0

    def step(self, row, price, previous_close):
        """row is present only at UTC midnight; previous_close is already closed."""
        a = self.accounts[0]
        if row is not None:
            a.target = execution.target(self.signals[0], row, None, a.target)
            if not a.target:
                self.locked = False
        # A risk exit is based on an observed close, never this bar's high/low.
        if self.entry is not None and previous_close is not None and not self.pending:
            self.high = max(self.high, previous_close)
            hit = (previous_close <= self.entry * (1-self.threshold) if self.kind == 'stop'
                   else previous_close >= self.entry * (1+self.threshold) if self.kind == 'take'
                   else previous_close <= self.high * (1-self.threshold))
            if hit:
                self.pending = True
                self.risk_signals += 1
        if self.pending:
            if a.execute(False, price):
                self.risk_exits += 1
                self.pending = False
                self.locked = a.target
                self.entry = self.high = None
                self.mark(price)
            else:
                self.risk_skips += 1
            return  # even if a daily signal agrees, no same-open re-entry
        if row is None:
            return
        if not a.target and a.btc > 0:
            if a.execute(False, price):
                self.entry = self.high = None
        elif a.target and not self.locked and a.cash >= execution.MIN_ORDER:
            if a.execute(True, price):
                self.entry = self.high = price
        self.mark(price)

    def result(self, name, price):
        return {**super().result(name, price), 'riskSignals': self.risk_signals,
                'riskExits': self.risk_exits, 'riskSkips': self.risk_skips,
                'reentryLocked': self.locked, 'pendingExit': self.pending}


def load(path):
    rows, features, digest = robustness.load(path)
    # robustness.load validates the exact OHLCV history and terminal open.
    # Extract previous closed candle closes from that same input; no terminal OHLC.
    raw = json.loads(path.read_text())
    lo, hi = rows[0][0], rows[-1][0]
    closes = [(r[0], r[4]) for r in raw['candles']['BTCUSDT'] if lo <= r[0] < hi]
    if len(closes) != len(rows)-1 or any(t != rows[i][0] or not math.isfinite(c) or c <= 0
                                         for i, (t, c) in enumerate(closes)):
        raise ValueError('Closed candle alignment mismatch')
    bars = [(t, p, None if i == 0 else closes[i-1][1]) for i, (t, p) in enumerate(rows)]
    return bars, features, digest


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
    controls = {n: adaptive.Strategy((n,), initial) for n in adaptive.CONTROLS}
    controls[adaptive.CANDIDATE] = adaptive.Strategy(adaptive.SLEEVES, initial)
    candidates = {f'{n}+{overlay}': ExitStrategy(n, initial, overlay) for n in EMA for overlay in OVERLAYS}
    all_strategies = {**controls, **candidates}
    for t,p,c in bars:
        for s in all_strategies.values(): s.mark(p)
        if t == hi: break
        row = features.loc[pd.to_datetime(t, unit='ms', utc=True)] if t % day == 0 else None
        if row is not None:
            for s in controls.values(): s.decide(row,p,t==lo)
        for s in candidates.values(): s.step(row,p,None if t==lo else c)
        for s in all_strategies.values(): s.observe(p)
    return {'start':start,'end_exclusive':stop,'initialUSDT':execution.INITIAL_BTC*initial,
            'bars':len(bars)-1,'results':sorted([s.result(n,bars[-1][1]) for n,s in all_strategies.items()],key=lambda x:x['finalUSDT'],reverse=True)}


def run(path, out):
    bars, features, digest = load(path)
    results = {}
    for scenario, costs in SCENARIOS.items():
        with robustness.costs(costs):
            results[scenario] = {n:simulate(bars,features,a,b) for n,a,b in robustness.PERIODS}
        print('Completed',scenario,flush=True)
    report = dict(version='ema-exits-v1',research_only=True,input_sha256=digest,overlays=OVERLAYS,
                  costs=SCENARIOS,results=results,final_period_globally_untouched=False,
                  rules='15m close trigger, next open fill; entry reference open; trailing peak closed prices; after risk sale lock until daily EMA cash then BTC; no same-bar reentry; pending exits retry; no terminal trade')
    out.parent.mkdir(parents=True,exist_ok=True)
    tmp=out.with_suffix(out.suffix+'.tmp');tmp.write_text(json.dumps(report,indent=2,allow_nan=False)+'\n');tmp.replace(out)
    for period,r in results['base'].items():
        stress={x['name']:x for x in results['combined_stress'][period]['results']}
        baseline={x['name']:x for x in r['results']}
        print(f"\n{period} | initial {r['initialUSDT']:.4f} USDT")
        print(f"{'strategy':29} {'USDT':>9} {'USDT%':>9} {'DD%':>8} {'trades':>7} {'exits':>6} {'delta pp':>9} {'stress%':>9}")
        for x in r['results']:
            n=x['name']; parent=baseline[n.split('+')[0]]
            print(f"{n:29} {x['finalUSDT']:9.4f} {x['returnUSDTpct']:9.2f} {x['maxDrawdownUSDTpct']:8.2f} {x['buys']+x['sells']:7} {x.get('riskExits',0):6} {x['returnUSDTpct']-parent['returnUSDTpct']:9.2f} {stress[n]['returnUSDTpct']:9.2f}")
    print('Saved',out)
    return report

if __name__=='__main__':
    p=argparse.ArgumentParser(description=__doc__)
    p.add_argument('--input',type=Path,default=Path('backtests/research-candles.json'))
    p.add_argument('--out',type=Path,default=Path('backtests/ema-exits-v1.json'))
    a=p.parse_args();run(a.input,a.out)
