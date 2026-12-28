"""Offline financial comparison of frozen v0.25 out-of-fold predictions."""
from __future__ import annotations
import argparse
import hashlib
import json
import math
from dataclasses import dataclass
from pathlib import Path

import numpy as np
import pandas as pd
from catboost_regime import BAR, END, CLASSES, make_features, read_daily

DAY = 86_400_000
INITIAL_BTC = .0011
FEE, SLIPPAGE, HALF_SPREAD, MIN_ORDER = .001, .0005, .0001, 1.
NAMES = ('catboost', 'crossEMA50_200', 'priceEMA50Band', 'volatilityEMA50', 'holdBTC', 'holdUSDT')
FOLDS = (('development-2024', '2024-01-01', '2025-01-01'),
         ('development-2025', '2025-01-01', '2026-01-01'),
         ('validation', '2026-01-01', '2026-07-01'))


def ms(t):
    return pd.Timestamp(t, tz='UTC').value // 1_000_000 if isinstance(t, str) and len(t)==10 else pd.Timestamp(t).value // 1_000_000


def predictions(path, report, digest):
    if (report.get('version') != 'catboost-regime-v1' or report.get('final_period_evaluated') is not False
            or report.get('input_btc_dev_valid_sha256') != digest or tuple(report.get('classes', ())) != CLASSES
            or report.get('horizon_days') != 7 or report.get('threshold') != .02):
        raise ValueError('Prediction report does not match v0.25 and input candles')
    raw = path.read_bytes()
    if hashlib.sha256(raw).hexdigest() != report.get('predictions_sha256'):
        raise ValueError('Prediction checksum mismatch; rerun v0.25')
    rows = json.loads(raw)
    expected = {t: name for name, start, stop in FOLDS for t in range(ms(start), ms(stop), DAY)}
    folds = {f['name']: f for f in report['folds']}
    for name, start, stop in FOLDS:
        f = folds[name]
        if (ms(f['start']) != ms(start) or ms(f['end_exclusive']) != ms(stop)
                or ms(f['train']['last_label_end']) >= ms(start)):
            raise ValueError('Training/evaluation boundary mismatch')
    result = {}
    for r in rows:
        t = ms(r['at'])
        if t in result or expected.get(t) != r['fold'] or t not in expected:
            raise ValueError('Unexpected or duplicate prediction day')
        p = r['probabilities']
        if set(p) != set(CLASSES) or any(not math.isfinite(p[c]) or not 0 <= p[c] <= 1 for c in CLASSES) or abs(sum(p.values())-1)>1e-6:
            raise ValueError('Invalid probability')
        label = max(CLASSES, key=lambda c: p[c])
        if label != r['predicted']:
            raise ValueError('Class/probabilities mismatch')
        # Never use the realized label or forward return to trade.
        result[t] = label
    if result.keys() != expected.keys():
        raise ValueError('Missing prediction days')
    return result


def floor_to(x, step):
    return math.floor(x / step + 1e-9) * step


@dataclass
class Account:
    btc: float = INITIAL_BTC
    cash: float = 0.
    target: bool = True
    fees: float = 0.
    slippage: float = 0.
    buys: int = 0
    sells: int = 0
    skips: int = 0
    peak: float = 0.
    peak_btc: float = INITIAL_BTC
    dd: float = 0.
    dd_btc: float = 0.
    exposure: float = 0.

    def mark(self, price):
        v = self.cash + self.btc * price
        b = v / price
        self.peak = max(self.peak, v)
        self.peak_btc = max(self.peak_btc, b)
        self.dd = max(self.dd, 100*(1-v/self.peak))
        self.dd_btc = max(self.dd_btc, 100*(1-b/self.peak_btc))
        return v

    def execute(self, buy, price):
        # Mirror tournament-core.ts execute for BTC only; quote precision 1e-6,
        # base precision 1e-8, full cash budget, fee in quote, minimum notional 1.
        quote = price * (1+HALF_SPREAD if buy else 1-HALF_SPREAD)
        fill = quote * (1+SLIPPAGE if buy else 1-SLIPPAGE)
        qty = floor_to(floor_to(self.cash/(1+FEE), 1e-6)/fill, 1e-8) if buy else floor_to(self.btc, 1e-8)
        value = qty*fill
        fee = value*FEE
        if qty <= 0 or value < MIN_ORDER or (buy and value+fee > self.cash+1e-9):
            self.skips += 1
            return False
        if buy:
            self.btc += qty
            self.cash = max(0., self.cash-value-fee)
            self.buys += 1
        else:
            self.btc = max(0., self.btc-qty)
            self.cash += value-fee
            self.sells += 1
        self.fees += fee
        self.slippage += qty*abs(fill-quote)
        self.mark(price)
        return True


def target(name, row, forecast, previous):
    if name == 'catboost':
        if forecast not in CLASSES:
            raise ValueError('Missing forecast')
        return True if forecast == 'bull' else False if forecast == 'bear' else previous
    if name == 'holdBTC': return True
    if name == 'holdUSDT': return False
    if name == 'crossEMA50_200': x, band = row['ema50_200'], 0.
    elif name == 'priceEMA50Band': x, band = row['close_ema50'], .02
    elif name == 'volatilityEMA50': x, band = row['close_ema50'], max(.01, row['vol_20d'])
    else: raise ValueError('Unknown strategy')
    if not math.isfinite(x) or not math.isfinite(band): raise ValueError('Missing EMA warmup')
    return True if x > band else False if x < -band else previous


def prices_for(path):
    raw = json.loads(path.read_text())
    # Read only evaluation opens, including the exact end-boundary mark (no trade there).
    lo, hi = ms(FOLDS[0][1]), ms(END)
    rows = [(r[0], r[1]) for r in raw['candles']['BTCUSDT'] if lo <= r[0] <= hi]
    if len(rows) != (hi-lo)//BAR+1 or any(t != lo+i*BAR or not math.isfinite(p) or p<=0 for i,(t,p) in enumerate(rows)):
        raise ValueError('Missing aligned 15m opens including final boundary')
    return rows


def simulate(rows, features, forecasts, start, stop):
    lo, hi = ms(start), ms(stop)
    bars = [(t,p) for t,p in rows if lo <= t <= hi]
    if len(bars) != (hi-lo)//BAR+1 or any(t!=lo+i*BAR or not math.isfinite(p) or p<=0 for i,(t,p) in enumerate(bars)):
        raise ValueError('Invalid simulation range')
    initial = INITIAL_BTC * bars[0][1]
    accounts = {n:Account(peak=initial) for n in NAMES}
    for t, price in bars:
        for a in accounts.values(): a.mark(price)
        if t == hi: break  # no terminal forced liquidation or signal
        if t % DAY == 0:
            row = features.loc[pd.to_datetime(t, unit='ms', utc=True)]
            for name, a in accounts.items():
                a.target = target(name,row,forecasts.get(t),a.target)
                # Passive controls never trade again after initialization.
                if name == 'holdBTC' or (name == 'holdUSDT' and t != lo): continue
                if a.target and a.cash >= MIN_ORDER: a.execute(True,price)
                elif not a.target and a.btc > 0:
                    filled = a.execute(False,price)
                    if name == 'holdUSDT' and not filled: raise ValueError('Initial USDT conversion failed')
        for a in accounts.values(): a.exposure += a.btc*price/(a.cash+a.btc*price)
    last = bars[-1][1]
    results = []
    for name,a in accounts.items():
        v = a.cash+a.btc*last
        results.append(dict(name=name, finalUSDT=v, returnUSDTpct=100*(v/initial-1),
                            finalSats=v/last*1e8, returnBTCpct=100*(v/last/INITIAL_BTC-1),
                            maxDrawdownUSDTpct=a.dd, maxDrawdownBTCpct=a.dd_btc,
                            buys=a.buys,sells=a.sells,feesUSDT=a.fees,slippageUSDT=a.slippage,
                            avgBTCExposurePct=100*a.exposure/(len(bars)-1),skips=a.skips,
                            cashUSDT=a.cash,btc=a.btc))
    return dict(start=str(start),end_exclusive=str(stop),initialUSDT=initial,bars=len(bars)-1,
                results=sorted(results,key=lambda x:x['finalUSDT'],reverse=True))


def run(input_path, prediction_dir, out):
    daily,digest = read_daily(input_path)
    report = json.loads((prediction_dir/'report.json').read_text())
    forecasts = predictions(prediction_dir/'predictions.json',report,digest)
    rows = prices_for(input_path)
    features = make_features(daily)
    periods = {name:simulate(rows,features,forecasts,start,stop) for name,start,stop in FOLDS}
    result = dict(version='catboost-financial-v1', research_only=True, final_period_evaluated=False,
                  source_predictions_sha256=report['predictions_sha256'],input_btc_dev_valid_sha256=digest,
                  assumptions=dict(initialBTC=INITIAL_BTC,fee=FEE,slippage=SLIPPAGE,halfSpread=HALF_SPREAD,minOrder=MIN_ORDER,
                                   rule='bull BTC, bear cash, sideways previous target; initial BTC; no threshold tuning',
                                   marks='15m opens and post-fill; no forced liquidation; independent periods'),periods=periods)
    out.parent.mkdir(parents=True,exist_ok=True)
    out.write_text(json.dumps(result,indent=2,allow_nan=False)+'\n')
    for name,p in periods.items():
        print(f"\n{name} | initial {p['initialUSDT']:.4f} USDT")
        print(f"{'strategy':20} {'USDT':>9} {'USDT%':>9} {'BTC%':>9} {'DD%':>9} {'buy/sell':>10} {'fees':>9}")
        for a in p['results']:
            print(f"{a['name']:20} {a['finalUSDT']:9.4f} {a['returnUSDTpct']:9.2f} {a['returnBTCpct']:9.2f} {a['maxDrawdownUSDTpct']:9.2f} {str(a['buys'])+'/'+str(a['sells']):>10} {a['feesUSDT']:9.4f}")
    print('Saved',out)
    return result


if __name__ == '__main__':
    p=argparse.ArgumentParser(description=__doc__)
    p.add_argument('--input',type=Path,default=Path('backtests/research-candles.json'))
    p.add_argument('--predictions',type=Path,default=Path('backtests/catboost-v1'))
    p.add_argument('--out',type=Path,default=Path('backtests/catboost-financial-v1.json'))
    a=p.parse_args()
    run(a.input,a.predictions,a.out)
