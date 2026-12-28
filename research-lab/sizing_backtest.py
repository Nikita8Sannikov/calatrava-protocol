"""v0.32: fixed and volatility-scaled BTC allocation. Offline only."""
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
MODES = ('fixed50', 'vol2')
BAND = .10  # absolute allocation fraction; not 10% of the allocation
VOL_TARGET = .02  # daily standard deviation, not a promised loss limit
SCENARIOS = {k: robustness.SCENARIOS[k] for k in ('base', 'combined_stress')}


def allocation(mode, row, bullish):
    if mode not in MODES:
        raise ValueError('Unknown allocation mode')
    if not bullish:
        return 0.
    if mode == 'fixed50':
        return .5
    vol = float(row['vol_20d'])
    if not math.isfinite(vol) or vol < 0:
        raise ValueError('Invalid daily volatility')
    return min(1., VOL_TARGET / vol) if vol > 0 else 1.


def rebalance(a, price, weight, *, deadband=BAND):
    """One partial fill at this open. Solve for target weight after costs,
    then round down to the same precision as the previous BTC simulator."""
    if not math.isfinite(price) or price <= 0 or not math.isfinite(weight) or not 0 <= weight <= 1:
        raise ValueError('Invalid price or allocation')
    if not math.isfinite(deadband) or not 0 <= deadband <= 1:
        raise ValueError('Invalid deadband')
    equity = a.cash + a.btc * price
    delta = weight * equity - a.btc * price
    if abs(delta) < 1e-10:
        return False
    buy = delta > 0
    # Zero allocation always attempts full exit; full allocation always tries
    # remaining cash. Interior allocations use a 10 percentage-point deadband.
    if 0 < weight < 1 and abs(delta) / equity < deadband:
        return False
    fee, slip, spread = execution.FEE, execution.SLIPPAGE, execution.HALF_SPREAD
    quote = price * (1 + spread if buy else 1 - spread)
    fill = quote * (1 + slip if buy else 1 - slip)
    if buy:
        unit_cost = fill * (1 + fee)
        raw = delta / (price + weight * (unit_cost - price))
        quote_budget = execution.floor_to(a.cash / (1 + fee), 1e-6)
        qty = execution.floor_to(min(raw, quote_budget / fill), 1e-8)
    else:
        unit_net = fill * (1 - fee)
        raw = -delta / (price - weight * (price - unit_net))
        qty = execution.floor_to(min(raw, a.btc), 1e-8)
    value = qty * fill
    commission = value * fee
    if qty <= 0 or value < execution.MIN_ORDER or (buy and value + commission > a.cash + 1e-9):
        # Ignore non-executable rounding dust, but report other rejected orders.
        if qty > 0 or (0 < weight < 1):
            a.skips += 1
        return False
    if buy:
        a.cash = max(0., a.cash - value - commission)
        a.btc += qty
        a.buys += 1
    else:
        a.btc = max(0., a.btc - qty)
        a.cash += value - commission
        a.sells += 1
    a.fees += commission
    a.slippage += qty * abs(fill - quote)
    a.mark(price)
    return True


class SizedStrategy(adaptive.Strategy):
    def __init__(self, name, price, mode):
        super().__init__((name,), price)
        self.mode = mode
        self.target_sum = 0.
        self.target_days = 0

    def decide(self, row, price, first):
        a = self.accounts[0]
        a.target = execution.target(self.signals[0], row, None, a.target)
        weight = allocation(self.mode, row, a.target)
        self.target_sum += weight
        self.target_days += 1
        rebalance(a, price, weight)
        self.mark(price)

    def result(self, name, price):
        return {**super().result(name, price), 'avgDailyTargetPct':100*self.target_sum/self.target_days}


def simulate(rows, features, start, stop):
    lo, hi = execution.ms(start), execution.ms(stop)
    bar, day = execution.BAR, execution.DAY
    bars = [(t,p) for t,p in rows if lo <= t <= hi]
    if (hi <= lo or lo % day or hi % day or len(bars) != (hi-lo)//bar+1
            or any(t != lo+i*bar or not math.isfinite(p) or p <= 0 for i,(t,p) in enumerate(bars))):
        raise ValueError('Invalid aligned history')
    initial = bars[0][1]
    strategies = {n:adaptive.Strategy((n,), initial) for n in adaptive.CONTROLS}
    strategies[adaptive.CANDIDATE] = adaptive.Strategy(adaptive.SLEEVES, initial)
    strategies.update({f'{n}+{mode}':SizedStrategy(n, initial, mode) for n in EMA for mode in MODES})
    for t,p in bars:
        for s in strategies.values(): s.mark(p)
        if t == hi: break
        if t % day == 0:
            row = features.loc[pd.to_datetime(t,unit='ms',utc=True)]
            for s in strategies.values(): s.decide(row,p,t==lo)
        for s in strategies.values(): s.observe(p)
    return {'start':start,'end_exclusive':stop,'initialUSDT':execution.INITIAL_BTC*initial,
            'bars':len(bars)-1,'results':sorted([s.result(n,bars[-1][1]) for n,s in strategies.items()],key=lambda x:x['finalUSDT'],reverse=True)}


def run(path, out):
    bars, features, digest = robustness.load(path)
    results = {}
    for scenario,costs in SCENARIOS.items():
        with robustness.costs(costs):
            results[scenario] = {n:simulate(bars,features,a,b) for n,a,b in robustness.PERIODS}
        print('Completed',scenario,flush=True)
    report = dict(version='ema-sizing-v1',research_only=True,input_sha256=digest,
                  costs=SCENARIOS,results=results,final_period_globally_untouched=False,
                  rules='Daily EMA signal; bear zero BTC, bull fixed 50% or min(100%,2%/closed 20d daily std); interior 10pp deadband; next open; one partial order; no leverage or terminal trade; initial BTC identical; no exit overlays')
    out.parent.mkdir(parents=True,exist_ok=True)
    tmp=out.with_suffix(out.suffix+'.tmp');tmp.write_text(json.dumps(report,indent=2,allow_nan=False)+'\n');tmp.replace(out)
    for period,r in results['base'].items():
        stress={x['name']:x for x in results['combined_stress'][period]['results']}
        baseline={x['name']:x for x in r['results']}
        print(f"\n{period} | initial {r['initialUSDT']:.4f} USDT")
        print(f"{'strategy':29} {'USDT':>9} {'USDT%':>9} {'DD%':>8} {'trades':>7} {'fees':>8} {'exposure%':>10} {'delta pp':>9} {'stress%':>9}")
        for x in r['results']:
            n=x['name']; parent=baseline[n.split('+')[0]]
            print(f"{n:29} {x['finalUSDT']:9.4f} {x['returnUSDTpct']:9.2f} {x['maxDrawdownUSDTpct']:8.2f} {x['buys']+x['sells']:7} {x['feesUSDT']:8.4f} {x['avgBTCExposurePct']:10.2f} {x['returnUSDTpct']-parent['returnUSDTpct']:9.2f} {stress[n]['returnUSDTpct']:9.2f}")
    print('Saved',out)
    return report

if __name__=='__main__':
    p=argparse.ArgumentParser(description=__doc__)
    p.add_argument('--input',type=Path,default=Path('backtests/research-candles.json'))
    p.add_argument('--out',type=Path,default=Path('backtests/ema-sizing-v1.json'))
    a=p.parse_args();run(a.input,a.out)
