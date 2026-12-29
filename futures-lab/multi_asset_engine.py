"""v0.7: matched single-market transfer tests; independent virtual accounts, not a joint portfolio."""
from __future__ import annotations
import argparse, hashlib, itertools, json, math
from contextlib import contextmanager
from dataclasses import asdict
from pathlib import Path
import numpy as np
from futures_backtest import BAR, DAY, PERIODS, daily_signals, ms
from futures_historical import validate_bars, validate_funding
import carver_engine as carver
import turtle_engine as turtle
import risk_engine as risk
from download_multi_history import SYMBOLS, START, END, ROOT, BTC, dataset_path
from download_bybit_history import BASE, atomic

VERSION='futures-multi-v07'
MODES=('long-flat','long-short')
OUT=Path('backtests/futures-multi-v07')


def load_asset(path,symbol):
    raw=path.read_bytes();d=json.loads(raw)
    if (d.get('version'),d.get('source'),d.get('category'),d.get('symbol'),d.get('start'),d.get('endExclusive'),d.get('intervalMs'))!=(1,BASE,'linear',symbol,START,END,BAR):raise ValueError(f'{symbol}: expected identical fixed history window and provenance')
    if d.get('fundingGapsOver8h')!=[]:raise ValueError('Funding gaps or missing check')
    trade=validate_bars(d['trade'],START,END,7);mark=validate_bars(d['mark'],START,END,5);fund=validate_funding(d['funding'],START,END)
    rules=d['rulesSnapshot'];instrument=rules['instrument']
    if instrument.get('symbol')!=symbol or instrument.get('contractType')!='LinearPerpetual' or instrument.get('settleCoin')!='USDT':raise ValueError('Wrong instrument metadata')
    if any(t.get('symbol')!=symbol for t in rules['riskTiers']):raise ValueError('Wrong risk tier symbol')
    tick=float(instrument['priceFilter']['tickSize'])
    if not math.isfinite(tick) or tick<=0:raise ValueError('Invalid tick size')
    costs=carver.rule_costs(rules)['snapshot'] # rejects unequal minQty/step; never silently rounds up
    return trade,mark,fund,hashlib.sha256(raw).hexdigest(),rules,tick,costs


@contextmanager
def turtle_tick(tick):
    # Single-threaded only. Reuse exact v0.4 code, including its intrabar policy.
    old=turtle.TICK;turtle.TICK=tick
    try:yield
    finally:turtle.TICK=old


def configurations():
    for s,m,t in itertools.product(carver.STRATEGIES,MODES,carver.TARGETS):yield ('carver',s,m,t)
    for s,m,r,u in itertools.product(turtle.SYSTEMS,MODES,turtle.RISKS,turtle.MAX_UNITS):yield ('turtle',s,m,r,u)
    for s,m,p in itertools.product(risk.SIGNALS,MODES,risk.POLICIES):yield ('risk',s,m,p)


def config_key(row):return tuple(row['config'])


def run_asset(symbol,path,out,periods=PERIODS):
    trade,mark,fund,digest,rules,tick,costs=load_asset(path,symbol)
    first=int(trade[0,0]);j0=(max(ms(hi) for _,_,hi in periods)-first)//BAR
    if not 0<j0<len(trade):raise ValueError('Missing terminal valuation bar')
    states,scalars,counts=carver.forecasts(trade[:j0]);cross=daily_signals(trade[:j0,:6])['cross50_200'];levels=turtle.daily_levels(trade[:j0]);
    rows=[(int(trade[k,0]),*map(float,trade[k,1:5]),*map(float,mark[k,1:5]),fund.get(int(trade[k,0]))) for k in range(j0)]
    results={};controls={};configs=list(configurations())
    with turtle_tick(tick):
        winners=turtle.shadow_winners(rows,levels)
        for name,lo,hi in periods:
            i,j=(ms(lo)-first)//BAR,(ms(hi)-first)//BAR
            if not 0<=i<j<=j0:raise ValueError('Missing period')
            if any(t not in states or t not in cross or t not in levels for t in range(ms(lo),ms(hi),DAY)):raise ValueError('Missing daily warmup')
            section=rows[i:j];terminal=(float(trade[j,1]),float(mark[j,1]));rr=[]
            controls[name]={'cashReturnPct':0.,'perpetualPriceReturnPctNoCosts':100*(terminal[0]/section[0][1]-1)}
            for initial in carver.CAPITALS:
                for cfg in configs:
                    family,*args=cfg
                    for case,cost in costs.items():
                        if family=='carver':result=carver.simulate(section,terminal,states,*args,cost,case,initial)
                        elif family=='turtle':result=turtle.simulate(section,terminal,levels,winners,*args,cost,case,initial)
                        else:result=risk.simulate(section,terminal,states,cross,*args,cost,case,initial)
                        rr.append(dict(config=list(cfg),initialUSDT=initial,case=case,**result))
                current=[r for r in rr if r['initialUSDT']==initial];b={config_key(r):r for r in current if r['case']=='base'};s={config_key(r):r for r in current if r['case']=='stress'}
                print(symbol,name,initial,'runs',len(current),'active',sum(r['opens']>0 for r in b.values()),sum(r['opens']>0 for r in s.values()),'both positive/no liq',sum(good(b[k]) and good(s[k]) for k in b),flush=True)
                for k in sorted(b,key=lambda k:min(b[k]['finalUSDT'],s[k]['finalUSDT']),reverse=True)[:3]:print(' ',k,'base/stress',round(b[k]['finalUSDT'],2),round(s[k]['finalUSDT'],2),'DD',round(max(b[k]['maxDrawdownPct'],s[k]['maxDrawdownPct']),2),'fills',b[k]['fills'],s[k]['fills'],flush=True)
            results[name]=rr
    prices=trade[(ms('2024-01-01')-first)//BAR:j0:96,1]
    step=costs['base'].qty_step;minimum=costs['base'].min_notional
    # Indicative smallest entry notional at each daily open, excluding costs.
    minimums=np.maximum(1,np.ceil(minimum/(prices*step)-1e-10))*prices*step
    lots=dict(medianMinNotional=float(np.median(minimums)),minMinNotional=float(np.min(minimums)),maxMinNotional=float(np.max(minimums)),fractionDaysAbove10=float(np.mean(minimums>10)),fractionDaysAbove25=float(np.mean(minimums>25)),fractionDaysAbove50=float(np.mean(minimums>50)))
    report=dict(version=VERSION,symbol=symbol,lotDiagnostics=lots,input_sha256=digest,historicalRulesVerified=False,rulesSnapshot=rules,turtleTick=tick,costs={k:asdict(v) for k,v in costs.items()},forecastScalars=scalars,calibrationCounts=counts,controls=controls,periods=results)
    out.parent.mkdir(parents=True,exist_ok=True);atomic(out,report);return report


def good(r):return bool(r['opens'] and not r['liquidations'] and r['returnPct']>0)
def primary(r):return good(r) and r['maxDrawdownPct']<=30 and r['fills']>=20


def summarize(reports):
    metrics=[];matched={};daily={}
    for report in reports:
        symbol=report['symbol']; periods=report['periods'];indices={p:{(r['initialUSDT'],config_key(r),r['case']):r for r in rr} for p,rr in periods.items()}
        cont=indices['continuous'];daily[symbol]=report['controls']
        for initial in carver.CAPITALS:
            for family in ('carver','turtle','risk'):
                keys=[k for k in cont if k[0]==initial and k[1][0]==family and k[2]=='base'];pairs=[(cont[k],cont[(k[0],k[1],'stress')]) for k in keys]
                robust=[(a,b) for a,b in pairs if good(a) and good(b)];filtered=[(a,b) for a,b in robust if primary(a) and primary(b)]
                all_periods=[(a,b) for a,b in robust if all(good(x[(initial,config_key(a),c)]) for x in indices.values() for c in ('base','stress'))]
                both=lambda f:sum(f(a) and f(b) for a,b in pairs)
                tops=sorted(robust,key=lambda ab:min(x['returnPct'] for x in ab),reverse=True)[:5]
                metrics.append(dict(symbol=symbol,initialUSDT=initial,family=family,configs=len(pairs),activeBoth=both(lambda r:r['opens']>0),profitableBothNoLiq=len(robust),primaryBoth=len(filtered),allPeriodsBoth=len(all_periods),top=[dict(config=a['config'],base=a['finalUSDT'],stress=b['finalUSDT'],worstDD=max(a['maxDrawdownPct'],b['maxDrawdownPct']),fills=[a['fills'],b['fills']]) for a,b in tops]))
                for a,b in pairs:
                    k=(initial,config_key(a));matched.setdefault(k,{})[symbol]=dict(baseReturnPct=a['returnPct'],stressReturnPct=b['returnPct'],activeBoth=bool(a['opens'] and b['opens']),positiveBothNoLiq=good(a) and good(b),primaryBoth=primary(a) and primary(b),allPeriodsBoth=all(good(x[(initial,config_key(a),c)]) for x in indices.values() for c in ('base','stress')))
    transfers=[dict(initialUSDT=k[0],config=list(k[1]),markets=v) for k,v in matched.items() if len(v)==len(reports) and len(reports)>1]
    return dict(version=VERSION,scope='independent single-market accounts; not joint portfolio; exploratory',symbols=[r['symbol'] for r in reports],inputHashes={r['symbol']:r['input_sha256'] for r in reports},totalRuns=sum(len(rr) for r in reports for rr in r['periods'].values()),rules={r['symbol']:{'lot':r['rulesSnapshot']['instrument']['lotSizeFilter'],'tick':r['turtleTick'],'observedAt':r['rulesSnapshot']['observedAt'],'lotDiagnostics':r['lotDiagnostics']} for r in reports},controls=daily,metrics=metrics,matchedTransfers=transfers,allMarketsAllPeriodsBoth=[r for r in transfers if all(x['allPeriodsBoth'] for x in r['markets'].values())],statisticalScreenPerformed=False,prospectiveApproved=[])


def run(symbols,root,btc,out):
    reports=[];out.mkdir(parents=True,exist_ok=True)
    for s in symbols:
        report=run_asset(s,dataset_path(s,root,btc),out/f'{s}.json');reports.append(report)
    summary=summarize(reports);atomic(out/'summary.json',summary);print('Saved',out/'summary.json','runs',summary['totalRuns'],'all markets/all periods',len(summary['allMarketsAllPeriodsBoth']),flush=True)
    return summary

if __name__=='__main__':
    p=argparse.ArgumentParser(description=__doc__);p.add_argument('--symbols',nargs='+',choices=SYMBOLS,default=list(SYMBOLS));p.add_argument('--data',type=Path,default=ROOT);p.add_argument('--btc',type=Path,default=BTC);p.add_argument('--out',type=Path,default=OUT);a=p.parse_args();run(list(dict.fromkeys(a.symbols)),a.data,a.btc,a.out)
