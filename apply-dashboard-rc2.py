#!/usr/bin/env python3
"""One-time local UI migration from the verified v0.37 app.js. No network/state access."""
import hashlib
from pathlib import Path
import subprocess

EXPECTED = 'e50aaa3d35f19424324685d920497a26e18b2448'
CHANGES = (
    ("metric='pnlBtcPct'", "metric='pnlPct'", 1),
    ('last.stats[b].pnlBtcPct-last.stats[a].pnlBtcPct', 'last.stats[b].pnlPct-last.stats[a].pnlPct', 4),
    ('if(i&&Math.abs(v.pnlBtcPct-prior)>1e-9)rank=i+1;prior=v.pnlBtcPct;', 'if(i&&Math.abs(v.pnlPct-prior)>1e-9)rank=i+1;prior=v.pnlPct;', 4),
    ('keys.map(k=>h.stats[k].pnlBtcPct)', 'keys.map(k=>h.stats[k].pnlPct)', 4),
    ('y(h.stats[k].pnlBtcPct)', 'y(h.stats[k].pnlPct)', 4),
    ("card.append(add(el('div','agent-pnl mono'),btc,usd))", "card.append(add(el('div','agent-pnl mono'),usd,btc))", 4),
    *((f'Доходность {x} в BTC', f'Доходность {x} в USDT', 1) for x in ('Quant','Hedge','Competitive','Hybrid','математических стратегий','команды и контрольных участников','соревновательных и контрольных участников','гибридных и контрольных участников')),
    ("line('Рейтинг до сделок',", "line('Рейтинг до сделок (BTC, вход модели)',", 1),
    ('Рейтинг перед сделками видит только Competitive AI.', 'Рейтинг по BTC перед сделками видит только Competitive AI; это исторический вход модели. Карточки и график выше ранжируются по USDT.', 1),
)

def blob_hash(data):
    return hashlib.sha1(f'blob {len(data)}\0'.encode()+data).hexdigest()

def transform(source):
    for old,new,count in CHANGES:
        if source.count(old)!=count:
            raise ValueError(f'Unexpected count for {old!r}; no changes written')
        source=source.replace(old,new)
    return source

def main():
    path=Path(__file__).resolve().parent/'docs'/'app.js'
    raw=path.read_bytes()
    if blob_hash(raw)!=EXPECTED:
        raise SystemExit('app.js differs from the verified v0.37 source. No changes made. If rc2 is already applied, do not run this script again.')
    changed=transform(raw.decode('utf-8'))
    # Check complete transformed JS before replacing the original.
    temp=path.with_name('app.rc2-check.js')
    if temp.exists():raise SystemExit(f'Temporary file already exists: {temp}')
    try:
        with temp.open('x',encoding='utf-8',newline='') as f:f.write(changed)
        subprocess.run(['node','--check',str(temp)],check=True)
        temp.replace(path)
    finally:
        if temp.exists():temp.unlink()
    print('Dashboard rc2: app.js updated; trading logic unchanged.')

if __name__=='__main__':main()
