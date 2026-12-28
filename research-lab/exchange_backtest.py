"""v0.36: frozen Bybit parameters on Binance spot BTCUSDT, identical cost model."""
from __future__ import annotations
import argparse
import csv
from datetime import date, datetime, timedelta, timezone
import hashlib
import io
import json
import math
from pathlib import Path
from urllib.request import urlopen
from zipfile import ZipFile
import optimize_ema as m

END='2026-12-24'
BAR=900_000
ROOT='https://data.binance.vision/data/spot'
PERIODS=(*m.DEV,*m.EVAL)
# Documented Binance spot maintenance, 2023-03-24. Only an exact, internal
# warmup gap is allowed; all missing candles in evaluated periods remain fatal.
KNOWN_WARMUP_GAP=(1679661900000,1679666400000)
OUTAGE_SOURCE='https://www.binance.com/en/support/announcement/detail/813a31506e9f478ea8c1058b425df87a'

def fill_known_warmup_gap(rows,expected,next_at):
    if ((expected,next_at)!=KNOWN_WARMUP_GAP or not rows or
        rows[-1][0]!=expected-BAR or next_at>m.ex.ms('2024-01-01') or
        expected//86_400_000!=next_at//86_400_000):
        raise ValueError(f'Gap, duplicate or unordered Binance candles: expected {expected}, got {next_at}')
    # Alignment only: previous observed close, no volume, no trades. The real
    # UTC daily closing candle remains intact. No future price is used.
    close=rows[-1][4]
    for t in range(expected,next_at,BAR): rows.append([t,close,close,close,close,0.])
    return dict(start_ms=expected,end_exclusive_ms=next_at,bars=(next_at-expected)//BAR,
                method='previous_close_warmup_only',source=OUTAGE_SOURCE)


def archive_plan(start,end):
    """Monthly archives for complete months; daily for partial months incl terminal day."""
    d=start
    while d<=end:
        following=date(d.year+(d.month==12),d.month%12+1,1)
        monthly=d.day==1 and following<=end
        tag=d.strftime('%Y-%m') if monthly else d.isoformat()
        yield f'{ROOT}/{"monthly" if monthly else "daily"}/klines/BTCUSDT/15m/BTCUSDT-15m-{tag}.zip'
        d=following if monthly else d+timedelta(days=1)

def fetch(url):
    with urlopen(url,timeout=40) as response:
        return response.read()

def verified_zip(url,cache,reader=fetch):
    name=url.rsplit('/',1)[1]; path=cache/name; checksum=cache/(name+'.CHECKSUM')
    if path.exists() and checksum.exists():
        raw=path.read_bytes(); expected=checksum.read_bytes()
    else:
        raw=reader(url); expected=reader(url+'.CHECKSUM')
    digest=hashlib.sha256(raw).hexdigest()
    fields=expected.decode('ascii').strip().split()
    if len(fields)!=2 or fields[0].lower()!=digest or fields[1].lstrip('*')!=name:
        raise ValueError('Checksum mismatch: '+name)
    path.write_bytes(raw); checksum.write_bytes(expected)
    return raw,digest

def parse_archive(raw):
    with ZipFile(io.BytesIO(raw)) as z:
        files=z.namelist()
        if len(files)!=1 or not files[0].endswith('.csv'): raise ValueError('Unexpected archive layout')
        with z.open(files[0]) as f:
            for i,r in enumerate(csv.reader(io.TextIOWrapper(f,encoding='utf-8'))):
                if i==0 and r and r[0].lower() in ('open_time','open time'): continue
                if len(r)!=12: raise ValueError('Invalid Binance kline')
                t=int(r[0]); scale=1000 if t>=10**15 else 1
                if t%scale: raise ValueError('Sub-millisecond candle timestamp')
                t//=scale
                values=list(map(float,r[1:6]))
                if t%BAR or not all(math.isfinite(v) for v in values) or min(values[:4])<=0 or values[4]<0 or values[1]<max(values[0],values[3]) or values[2]>min(values[0],values[3]):
                    raise ValueError('Invalid Binance candle')
                yield [t,*values]

def download(start_ms,end_ms,out,cache,reader=fetch):
    if out.exists(): raise FileExistsError(out)
    cache.mkdir(parents=True,exist_ok=True); out.parent.mkdir(parents=True,exist_ok=True)
    start=datetime.fromtimestamp(start_ms/1000,timezone.utc).date(); end=datetime.fromtimestamp(end_ms/1000,timezone.utc).date()
    rows=[]; sources=[]; gaps=[]; expected=start_ms
    for url in archive_plan(start,end):
        raw,digest=verified_zip(url,cache,reader)
        for row in parse_archive(raw):
            if not start_ms<=row[0]<=end_ms: continue
            if row[0]!=expected:
                gap=fill_known_warmup_gap(rows,expected,row[0]); gaps.append(gap)
                print(f'Known warmup outage: aligned {gap["bars"]} missing bars; no trading period affected',flush=True)
                expected=row[0]
            rows.append(row); expected+=BAR
        sources.append(dict(url=url,sha256=digest))
        print('Verified',url.rsplit('/',1)[1],flush=True)
    if expected!=end_ms+BAR: raise ValueError('Missing terminal candle')
    m.atomic(out,dict(version=1,exchange='binance',market='spot',interval='15m',candles={'BTCUSDT':rows},sources=sources,warmup_gaps=gaps))

def configs(frozen):
    if frozen.get('version')!='ema-optuna-v1' or frozen.get('trials_per_family')!=1000 or set(frozen.get('selected',{}))!=set(m.FAMILIES):
        raise ValueError('Expected frozen v0.34 4000-trial manifest')
    result={}
    for f in (*m.FAMILIES,'holdBTC','holdUSDT'):
        result[f+'-baseline']=(f,dict(m.DEFAULT))
        if f in m.FAMILIES:
            result[f+'-optimized']=(f,dict(frozen['selected'][f]['config']))
    for f in ('band','volatility'):
        result[f+'-stop5']=(f,{**m.DEFAULT,'exit':'stop','threshold':.05})
        result[f+'-vol2-stop5']=(f,{**m.DEFAULT,'exit':'stop','threshold':.05,'sizing':'vol','cap':1.,'vol_target':.02})
    return result

def compare(bybit,binance,frozen,periods=PERIODS):
    if bybit.start!=binance.start or len(bybit.opens)!=len(binance.opens): raise ValueError('Unequal candle coverage; match warmup and terminal date')
    if bybit.digest==binance.digest: raise ValueError('Identical datasets; not an exchange comparison')
    result={}
    for name,(family,p) in configs(frozen).items():
        a=m.evaluate(bybit,family,p,periods); b=m.evaluate(binance,family,p,periods)
        result[name]=dict(family=family,config=p,bybit=a,binance=b,delta_pp={s:{k:b[s][k]['returnUSDTpct']-a[s][k]['returnUSDTpct'] for k,_,_ in periods} for s in m.SCENARIOS})
    return result

def run(bybit_path,binance_path,frozen_path,out,cache):
    if out.exists(): raise FileExistsError(out)
    frozen=json.loads(frozen_path.read_text()); configs(frozen)
    bybit=m.load(bybit_path,END)
    if m.load(bybit_path,'2026-01-01').digest!=frozen['development_sha256']: raise ValueError('Bybit development digest differs from optimization')
    original=json.loads(frozen_path.with_name('report.json').read_text())
    if original.get('evaluation_sha256')!=bybit.digest or original.get('selected')!=frozen['selected']:
        raise ValueError('Bybit evaluation history or frozen parameters differ from original report')
    if not binance_path.exists(): download(bybit.start,m.ex.ms(END),binance_path,cache)
    raw=json.loads(binance_path.read_text())
    if raw.get('exchange')!='binance' or raw.get('market')!='spot' or raw.get('interval')!='15m' or not raw.get('sources'): raise ValueError('Expected Binance spot archive dataset with provenance')
    binance=m.load(binance_path,END)
    result=compare(bybit,binance,frozen)
    report=dict(version='ema-exchange-v1',research_only=True,globally_untouched_holdout=False,identical_simulated_costs_not_exchange_fee_schedules=True,bybit_sha256=bybit.digest,binance_sha256=binance.digest,binance_warmup_gaps=raw.get('warmup_gaps',[]),frozen_sha256=hashlib.sha256(frozen_path.read_bytes()).hexdigest(),periods=PERIODS,scenarios=m.SCENARIOS,results=result)
    out.parent.mkdir(parents=True,exist_ok=True); m.atomic(out,report)
    for period,_,_ in PERIODS:
        print('\n'+period+' | return% / max DD% / stress return%')
        print(f'{"strategy":25} {"Bybit":>9} {"Binance":>9} {"delta pp":>9} {"DD Bybit":>9} {"DD Binance":>10} {"stress B":>9} {"stress BN":>10}')
        for name,r in result.items():
            a=r['bybit']['base'][period]; b=r['binance']['base'][period]; sa=r['bybit']['combined_stress'][period]; sb=r['binance']['combined_stress'][period]
            print(f'{name:25} {a["returnUSDTpct"]:9.2f} {b["returnUSDTpct"]:9.2f} {r["delta_pp"]["base"][period]:9.2f} {a["maxDrawdownUSDTpct"]:9.2f} {b["maxDrawdownUSDTpct"]:10.2f} {sa["returnUSDTpct"]:9.2f} {sb["returnUSDTpct"]:10.2f}')
    print('Saved',out); return report

if __name__=='__main__':
    p=argparse.ArgumentParser(description=__doc__)
    p.add_argument('--bybit',type=Path,default=Path('backtests/research-candles.json'))
    p.add_argument('--binance',type=Path,default=Path('backtests/binance-btc-15m.json'))
    p.add_argument('--frozen',type=Path,default=Path('backtests/ema-optuna-4000/frozen.json'))
    p.add_argument('--out',type=Path,default=Path('backtests/ema-exchange-v1.json'))
    p.add_argument('--cache',type=Path,default=Path('backtests/binance-archives'))
    a=p.parse_args(); run(a.bybit,a.binance,a.frozen,a.out,a.cache)
