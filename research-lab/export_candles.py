"""Export local Freqtrade spot candles for the offline TypeScript simulator."""
import argparse
import hashlib
import json
import math
from pathlib import Path

SYMBOLS = ('BTC', 'ETH', 'SOL')
BAR = 900_000


def export(source: Path, out: Path):
    import pandas as pd
    candles, sources = {}, {}
    for s in SYMBOLS:
        files = sorted(source.rglob(f'{s}_USDT-15m.feather'))
        if len(files) != 1:
            raise ValueError(f'Expected exactly one {s}_USDT-15m.feather: {files}')
        path = files[0]
        df = pd.read_feather(path)
        cols = ['date', 'open', 'high', 'low', 'close', 'volume']
        df = df[cols].copy()
        df['date'] = pd.to_datetime(df['date'], utc=True, errors='raise')
        df = df.sort_values('date')
        rows = []
        for date, *raw in df.itertuples(index=False, name=None):
            t = int(date.value // 1_000_000)
            o,h,l,c,v = map(float,raw)
            if t % BAR or not all(math.isfinite(x) for x in (o,h,l,c,v)) or min(o,h,l,c) <= 0 or v < 0 or h < max(o,c) or l > min(o,c):
                raise ValueError(f'Invalid OHLCV {s} {date}')
            if rows and t - rows[-1][0] != BAR:
                raise ValueError(f'Gap or duplicate {s} at {date}; no synthetic gap filling')
            rows.append([t,o,h,l,c,v])
        if not rows:
            raise ValueError(f'Empty file {path}')
        candles[s+'USDT'] = rows
        sources[s] = {'file': path.name, 'rows': len(rows), 'sha256': hashlib.sha256(path.read_bytes()).hexdigest(), 'first': str(df.date.iloc[0]), 'last': str(df.date.iloc[-1])}
    timestamps = [r[0] for r in candles['BTCUSDT']]
    for s, rows in candles.items():
        if [r[0] for r in rows] != timestamps:
            raise ValueError(f'Unequal candle timestamps for {s}')
    out.parent.mkdir(parents=True, exist_ok=True)
    temp = out.with_suffix(out.suffix + '.tmp')
    with temp.open('w') as f:
        json.dump({'version':1,'sources':sources,'candles':candles}, f, separators=(',',':'), allow_nan=False)
    temp.replace(out)
    print(json.dumps({'out':str(out),'sources':sources}, indent=2))

if __name__ == '__main__':
    p=argparse.ArgumentParser(description=__doc__)
    p.add_argument('--source',type=Path,required=True)
    p.add_argument('--out',type=Path,required=True)
    a=p.parse_args()
    export(a.source,a.out)
