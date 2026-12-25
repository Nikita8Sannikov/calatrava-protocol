"""Offline Momentum-entry QLoRA experiment. No exchange orders or external API keys."""
from __future__ import annotations
import argparse
import bisect
import hashlib
import json
import math
import statistics
from datetime import datetime, timezone
from pathlib import Path

SYMBOLS = ('BTC', 'ETH', 'SOL')
BAR = 900
HORIZON = 96  # 24 hours, 15-minute candles
INTERVAL = 6 * 3600
FEE = .001
SLIPPAGE = .0005
HALF_SPREAD = .0001  # historical bid/ask unavailable; explicit assumption
STAKE = 10.0
MODEL = 'mlx-community/Qwen3-4B-Instruct-2507-4bit'
SYSTEM = ('You are a spot trading entry filter. A Momentum breakout is already confirmed. '
          'Decide whether a hypothetical 10 USDT purchase is likely to outperform keeping that '
          'amount in cash over the next 24 hours after entry and exit fees, spread and slippage. '
          'The goal is positive incremental BTC-equivalent at exit. Use only the given historical '
          'features; no forecasts supplied as facts. Reply with exactly APPROVE or VETO.')


def epoch(s):
    return int(datetime.fromisoformat(s.replace('Z', '+00:00')).replace(tzinfo=timezone.utc).timestamp()) if len(s)==10 else int(datetime.fromisoformat(s.replace('Z', '+00:00')).timestamp())


def iso(t):
    return datetime.fromtimestamp(t, timezone.utc).isoformat()


def ema(xs, n):
    a = 2 / (n+1)
    result = [xs[0]]
    for x in xs[1:]:
        result.append(a*x + (1-a)*result[-1])
    return result


def rsi(xs, n=14):
    diffs = [b-a for a,b in zip(xs,xs[1:])]
    g = sum(max(d,0) for d in diffs[:n])/n
    l = sum(max(-d,0) for d in diffs[:n])/n
    for d in diffs[n:]:
        g=(g*(n-1)+max(d,0))/n
        l=(l*(n-1)+max(-d,0))/n
    return 50 if g==l==0 else 100 if l==0 else 100-100/(1+g/l)


def features(rows):
    if len(rows)!=32 or any(b[0]-a[0]!=BAR for a,b in zip(rows,rows[1:])):
        raise ValueError('32 contiguous closed candles required')
    closes=[r[4] for r in rows]; c=closes[-1]
    e9=ema(closes,9)[-1]; e21=ema(closes,21)[-1]
    macd=[a-b for a,b in zip(ema(closes,12),ema(closes,26))]
    h=macd[-1]-ema(macd,9)[-1]
    high=max(r[2] for r in rows[-13:-1])
    ret=[100*(b/a-1) for a,b in zip(closes,closes[1:])]
    mean_vol=statistics.mean(r[5] for r in rows[:-1])
    raw={'rsi14':rsi(closes),'close_vs_ema21_pct':100*(c/e21-1),
         'ema9_vs_ema21_pct':100*(e9/e21-1),'macd_hist_pct':100*h/c,
         'breakout_3h_pct':100*(c/high-1),'return_4h_pct':100*(c/closes[-17]-1),
         'return_15m_pct':ret[-1],'volatility_15m_pct':statistics.pstdev(ret),
         'last_volume_vs_mean':rows[-1][5]/mean_vol if mean_vol else None}
    return {k:round(v,6) if v is not None else None for k,v in raw.items()}


def load_rows(path):
    import pandas as pd
    df=pd.read_feather(path) if path.suffix=='.feather' else pd.read_csv(path)
    columns=['date','open','high','low','close','volume']
    if not set(columns)<=set(df.columns):
        raise ValueError(f'Missing OHLCV columns: {path}')
    df=df[columns].copy(); df['date']=pd.to_datetime(df['date'],utc=True,errors='raise')
    df=df.sort_values('date')
    rows=[]
    for date,*v in df.itertuples(index=False,name=None):
        t=int(date.timestamp()); vals=tuple(float(x) for x in v)
        o,h,l,c,vol=vals
        if t%BAR or not all(map(math.isfinite,vals)) or min(o,h,l,c)<=0 or vol<0 or h<max(o,c) or l>min(o,c):
            raise ValueError(f'Invalid OHLCV at {date} in {path}')
        if rows and t<=rows[-1][0]: raise ValueError(f'Duplicate candle at {date} in {path}')
        rows.append((t,*vals))
    return rows


def file_for(root,symbol):
    matches=sorted(p for ext in ('feather','csv') for p in root.rglob(f'{symbol}_USDT-15m.{ext}') if p.is_file())
    if len(matches)!=1:
        raise ValueError(f'Expected one {symbol}_USDT-15m.feather or .csv under {root}; found {matches}')
    return matches[0]


def opportunity(series,t,symbol,stop):
    # t is the open of the next bar: the preceding bar is closed; no future features.
    rows=series[symbol]; btc=series['BTC']; end=t+HORIZON*BAR
    if end>=stop: return None
    window=[rows.get(t-i*BAR) for i in range(32,0,-1)]
    bwindow=[btc.get(t-i*BAR) for i in range(32,0,-1)]
    if any(x is None for x in window+bwindow): return None
    if any(t+i*BAR not in rows or t+i*BAR not in btc for i in range(HORIZON+1)): return None
    f=features(window); bf=features(bwindow)
    # Raw closes/EMA match the current Quant signal, without portfolio constraints.
    closes=[r[4] for r in window]
    if closes[-1]<=max(r[2] for r in window[-13:-1]) or closes[-1]<=ema(closes,21)[-1]: return None
    buy=rows[t][1]*(1+HALF_SPREAD)*(1+SLIPPAGE)
    sell=rows[end][1]*(1-HALF_SPREAD)*(1-SLIPPAGE)
    quantity=STAKE/(buy*(1+FEE)); proceeds=quantity*sell*(1-FEE)
    pnl=proceeds-STAKE; sats=pnl/btc[end][1]*1e8
    label='APPROVE' if pnl>0 else 'VETO'
    prompt={'candidate':symbol+'/USDT','candidate_features':f,'btc_context':bf,
            'entry_budget_usdt':STAKE,'holding_hours':24,'fee_each_side_pct':FEE*100,
            'slippage_each_side_pct':SLIPPAGE*100,'assumed_half_spread_pct':HALF_SPREAD*100}
    example={'messages':[{'role':'system','content':SYSTEM},{'role':'user','content':json.dumps(prompt,separators=(',',':'),allow_nan=False)},{'role':'assistant','content':label}]}
    meta={'entry_at':iso(t),'exit_at':iso(end),'symbol':symbol,'label':label,'net_pnl_usdt':pnl,'incremental_sats':sats,'rsi14':f['rsi14']}
    return example,meta


def metric(meta,predictions):
    if len(meta)!=len(predictions) or not meta: raise ValueError('Invalid evaluation size')
    chosen=[m for m,p in zip(meta,predictions) if p=='APPROVE']
    good=sum(p==m['label'] for p,m in zip(predictions,meta))
    return {'samples':len(meta),'approved':len(chosen),'invalid':sum(p not in ('APPROVE','VETO') for p in predictions),
            'accuracy':round(good/len(meta),4),'net_pnl_usdt_sum':round(sum(m['net_pnl_usdt'] for m in chosen),6),
            'incremental_sats_sum':round(sum(m['incremental_sats'] for m in chosen),2),
            'mean_net_pnl_usdt_per_entry':round(statistics.mean(m['net_pnl_usdt'] for m in chosen),6) if chosen else None}


def baselines(meta):
    return {'approve_all':metric(meta,['APPROVE']*len(meta)), 'veto_all':metric(meta,['VETO']*len(meta)),
            'rsi_filter':metric(meta,['APPROVE' if m['rsi14']<70 else 'VETO' for m in meta])}


def write_jsonl(path,rows):
    with path.open('w',encoding='utf-8') as f:
        for row in rows: f.write(json.dumps(row,ensure_ascii=False,allow_nan=False)+'\n')


def read_jsonl(path):
    with path.open(encoding='utf-8') as f: return [json.loads(line) for line in f if line.strip()]


def build(args):
    root=Path(args.source).expanduser(); out=Path(args.out)
    if out.exists(): raise SystemExit(f'Output already exists: {out}; use a new --out directory')
    files={s:file_for(root,s) for s in SYMBOLS}
    series={s:{row[0]:row for row in load_rows(p)} for s,p in files.items()}
    edges=[epoch(s) for s in (args.train_start,args.valid_start,args.test_start,args.end)]
    if edges!=sorted(set(edges)): raise ValueError('Require increasing split boundaries')
    manifest={'version':'entry-filter-v1','model':MODEL,'horizon_hours':24,'interval_hours':6,
              'fee':FEE,'slippage':SLIPPAGE,'assumed_half_spread':HALF_SPREAD,'stake_usdt':STAKE,
              'sources':{s:{'name':p.name,'sha256':hashlib.sha256(p.read_bytes()).hexdigest(),'rows':len(series[s]),'first':iso(min(series[s])),'last':iso(max(series[s]))} for s,p in files.items()},'splits':{}}
    if any(min(series[s])>edges[0]-32*BAR or max(series[s])<edges[-1]-BAR for s in SYMBOLS):
        raise ValueError('Source coverage does not span requested dates plus initial warmup; adjust dates explicitly')
    # Compute all splits before writing. No label is allowed to cross a split boundary.
    datasets={}
    for i,name in enumerate(('train','valid','test')):
        start,stop=edges[i:i+2]; items=[]
        for t in range(((start+INTERVAL-1)//INTERVAL)*INTERVAL,stop,INTERVAL):
            for s in SYMBOLS:
                x=opportunity(series,t,s,stop)
                if x is not None: items.append(x)
        if not items: raise ValueError(f'Empty {name} split')
        examples,meta=map(list,zip(*items)); datasets[name]=(examples,meta)
        manifest['splits'][name]={'start':iso(start),'end_exclusive':iso(stop),'samples':len(meta),'approve':sum(m['label']=='APPROVE' for m in meta),'veto':sum(m['label']=='VETO' for m in meta)}
    if min(manifest['splits']['train'][k] for k in ('approve','veto'))<10:
        raise ValueError('Too few examples of one label in train split')
    out.mkdir(parents=True,exist_ok=False)
    for name,(examples,meta) in datasets.items():
        write_jsonl(out/f'{name}.jsonl',examples);write_jsonl(out/f'{name}.meta.jsonl',meta)
    (out/'manifest.json').write_text(json.dumps(manifest,indent=2),encoding='utf-8')
    print(json.dumps(manifest,indent=2))


def evaluate(args):
    from mlx_lm import load,generate
    from mlx_lm.sample_utils import make_sampler
    root=Path(args.data); split=args.split
    ds=read_jsonl(root/f'{split}.jsonl'); meta=read_jsonl(root/f'{split}.meta.jsonl')
    if len(ds)!=len(meta) or any(x['messages'][-1]['content']!=m['label'] for x,m in zip(ds,meta)): raise ValueError('Dataset metadata mismatch')
    target=Path(args.output)
    if target.exists(): raise SystemExit(f'Result already exists: {target}')
    kw={'adapter_path':args.adapter} if args.adapter else {}
    model,tokenizer=load(args.model,**kw);sampler=make_sampler(temp=0.0)
    predictions=[]; raw=[]
    for i,x in enumerate(ds,1):
        prompt=tokenizer.apply_chat_template(x['messages'][:-1],tokenize=False,add_generation_prompt=True)
        ans=generate(model,tokenizer,prompt=prompt,max_tokens=12,sampler=sampler,verbose=False).strip()
        pred=ans if ans in ('APPROVE','VETO') else 'INVALID'
        predictions.append(pred);raw.append(ans)
        if i%25==0 or i==len(ds): print(f'{i}/{len(ds)}',flush=True)
    result={'model':args.model,'adapter':args.adapter,'split':split,'dataset_sha256':hashlib.sha256((root/f'{split}.jsonl').read_bytes()).hexdigest(),
            'metrics':metric(meta,predictions),'baselines':baselines(meta),'predictions':[{'entry_at':m['entry_at'],'symbol':m['symbol'],'prediction':p,'raw':r} for m,p,r in zip(meta,predictions,raw)]}
    target.parent.mkdir(parents=True,exist_ok=True);target.write_text(json.dumps(result,indent=2),encoding='utf-8')
    print(json.dumps({k:v for k,v in result.items() if k!='predictions'},indent=2))


def main():
    p=argparse.ArgumentParser(description=__doc__); sp=p.add_subparsers(dest='command',required=True)
    b=sp.add_parser('build');b.add_argument('--source',default='~/freqtrade-lab/user_data/data/bybit');b.add_argument('--out',default='lora-lab/data');b.add_argument('--train-start',default='2026-01-01');b.add_argument('--valid-start',default='2026-10-01');b.add_argument('--test-start',default='2026-12-01');b.add_argument('--end',default='2026-12-20');b.set_defaults(fn=build)
    e=sp.add_parser('evaluate');e.add_argument('--data',default='lora-lab/data');e.add_argument('--model',default=MODEL);e.add_argument('--adapter');e.add_argument('--split',choices=['valid','test'],default='valid');e.add_argument('--output',required=True);e.set_defaults(fn=evaluate)
    args=p.parse_args();args.fn(args)

if __name__=='__main__': main()
