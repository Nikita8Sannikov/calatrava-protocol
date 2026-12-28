"""Offline sensitivity analysis of frozen v0.27 portfolios. No optimization."""
from __future__ import annotations
import argparse
from contextlib import contextmanager
import hashlib
import json
import math
from pathlib import Path
import numpy as np
import pandas as pd
import adaptive_backtest as adaptive
import catboost_backtest as execution
from catboost_regime import make_features

FINAL = '2026-12-24'
SCENARIOS = {
    'base': dict(fee=.001, slippage=.0005, halfSpread=.0001, minOrder=1.),
    'higher_spread': dict(fee=.001, slippage=.0005, halfSpread=.0005, minOrder=1.),
    'double_fee_slippage': dict(fee=.002, slippage=.001, halfSpread=.0001, minOrder=1.),
    'minimum_5': dict(fee=.001, slippage=.0005, halfSpread=.0001, minOrder=5.),
    'combined_stress': dict(fee=.002, slippage=.001, halfSpread=.0005, minOrder=5.),
}
PERIODS = (*execution.FOLDS, ('final','2026-07-01',FINAL), ('continuous','2024-01-01',FINAL))

@contextmanager
def costs(s):
    # Reuse the exact previous simulator. Only for sequential, single-process research.
    attrs={'FEE':s['fee'],'SLIPPAGE':s['slippage'],'HALF_SPREAD':s['halfSpread'],'MIN_ORDER':s['minOrder']}
    if any(not math.isfinite(v) or v<0 for v in attrs.values()) or attrs['MIN_ORDER']<=0 or any(attrs[k]>=1 for k in ('FEE','SLIPPAGE','HALF_SPREAD')):
        raise ValueError('Invalid execution assumptions')
    old=[(m,k,getattr(m,k)) for m in (adaptive,execution) for k in attrs]
    try:
        for m,k,_ in old: setattr(m,k,attrs[k])
        yield
    finally:
        for m,k,v in old: setattr(m,k,v)


def load(path, end=FINAL):
    raw=json.loads(path.read_text())
    if raw.get('version')!=1: raise ValueError('Expected history version 1')
    end_ms=execution.ms(end)
    # Include exactly the terminal open, but no terminal candle in signals.
    a=np.asarray([r for r in raw['candles']['BTCUSDT'] if r[0]<end_ms],dtype=np.float64)
    if a.ndim!=2 or a.shape[1]!=6 or len(a)<96 or not np.isfinite(a).all(): raise ValueError('Invalid OHLCV')
    t,o,h,l,c,v=a.T
    if (np.any(t%execution.BAR) or np.any(np.diff(t)!=execution.BAR) or np.any(a[:,1:5]<=0) or np.any(v<0) or np.any(h<np.maximum(o,c)) or np.any(l>np.minimum(o,c)) or t[-1]!=end_ms-execution.BAR):
        raise ValueError('Invalid/gapped BTC candles or missing final day')
    terminal=[r[1] for r in raw['candles']['BTCUSDT'] if r[0]==end_ms]
    if len(terminal)!=1 or not math.isfinite(terminal[0]) or terminal[0]<=0: raise ValueError('Missing/invalid terminal open')
    frame=pd.DataFrame(a[:,1:],index=pd.to_datetime(t.astype('int64'),unit='ms',utc=True),columns=['open','high','low','close','volume'])
    groups=frame.resample('D')
    daily=groups.agg({'open':'first','high':'max','low':'min','close':'last','volume':'sum'}).loc[groups.size()==96]
    if daily.empty or not daily.index.equals(pd.date_range(daily.index[0],daily.index[-1],freq='D')): raise ValueError('Missing complete days')
    if daily.index[-1]!=pd.Timestamp(end,tz='UTC')-pd.Timedelta(days=1): raise ValueError('Missing final complete day')
    # The simulator reads only backward-looking indicators, never labels or future returns.
    features=make_features(daily)[['ema50_200','close_ema50','vol_20d']]
    rows=list(zip(t.astype('int64').tolist(),o.tolist()))+[(end_ms,terminal[0])]
    digest=hashlib.sha256(a.astype('<f8').tobytes()+np.asarray(terminal,dtype='<f8').tobytes()).hexdigest()
    return rows,features,digest


def compare(rows,features,periods=PERIODS,scenarios=SCENARIOS):
    result={}
    for scenario,s in scenarios.items():
        with costs(s):
            result[scenario]={name:adaptive.simulate(rows,features,start,end) for name,start,end in periods}
    return result


def run(path,out):
    rows,features,digest=load(path)
    results=compare(rows,features)
    report=dict(version='ema-robustness-v1',research_only=True,final_period_evaluated=True,
                final_period_globally_untouched=False,input_sha256=digest,scenarios=SCENARIOS,results=results,
                assumptions='Frozen v0.27 strategies; 0.0011 BTC each, independent period starts except continuous; no rebalancing; 15m marks; no forced liquidation; synthetic costs')
    out.parent.mkdir(parents=True,exist_ok=True)
    tmp=out.with_suffix(out.suffix+'.tmp');tmp.write_text(json.dumps(report,indent=2,allow_nan=False)+'\n');tmp.replace(out)
    for name,period in results['base'].items():
        print(f"\n{name} | initial {period['initialUSDT']:.4f} USDT")
        print(f"{'strategy':22} {'USDT':>10} {'USDT%':>9} {'DD%':>8} {'trades':>7} {'stress%':>9} {'stressDD%':>10}")
        stress={a['name']:a for a in results['combined_stress'][name]['results']}
        for a in period['results']:
            b=stress[a['name']]
            print(f"{a['name']:22} {a['finalUSDT']:10.4f} {a['returnUSDTpct']:9.2f} {a['maxDrawdownUSDTpct']:8.2f} {a['buys']+a['sells']:7} {b['returnUSDTpct']:9.2f} {b['maxDrawdownUSDTpct']:10.2f}")
    print('\nContinuous: isolated cost sensitivities (USDT return %)')
    names=[a['name'] for a in results['base']['continuous']['results']]
    print(f"{'strategy':22} "+' '.join(f'{s:>21}' for s in SCENARIOS))
    for n in names:
        print(f'{n:22} '+' '.join(f"{next(a['returnUSDTpct'] for a in results[s]['continuous']['results'] if a['name']==n):21.2f}" for s in SCENARIOS))
    print('Saved',out)
    return report

if __name__=='__main__':
    p=argparse.ArgumentParser(description=__doc__)
    p.add_argument('--input',type=Path,default=Path('backtests/research-candles.json'))
    p.add_argument('--out',type=Path,default=Path('backtests/ema-robustness-v1.json'))
    a=p.parse_args();run(a.input,a.out)
