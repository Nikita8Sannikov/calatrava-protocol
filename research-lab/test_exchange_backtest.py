import hashlib
import io
import json
from datetime import date
from pathlib import Path
import tempfile
import unittest
from zipfile import ZipFile
import numpy as np
import exchange_backtest as e
import optimize_ema as m
from test_optimize_ema import synthetic


def archive(rows):
    b=io.BytesIO()
    with ZipFile(b,'w') as z:
        z.writestr('BTCUSDT.csv','\n'.join(','.join(map(str,r)) for r in rows))
    return b.getvalue()


def row(t): return [t,50000,51000,49000,50500,1,0,0,0,0,0,0]

def manifest():
    return dict(version='ema-optuna-v1',trials_per_family=1000,selected={f:{'config':dict(m.DEFAULT)} for f in m.FAMILIES})

class ExchangeTest(unittest.TestCase):
    def test_plan_monthly_daily(self):
        p=list(e.archive_plan(date(2024,11,1),date(2024,12,2)))
        self.assertEqual(len(p),3)
        self.assertIn('/monthly/',p[0]); self.assertTrue(p[0].endswith('2024-11.zip'))
        self.assertTrue(p[-1].endswith('2024-12-02.zip'))
    def test_timestamp_units(self):
        a=m.ex.ms('2024-12-31'); b=m.ex.ms('2025-01-01')
        r=list(e.parse_archive(archive([row(a),row(b*1000)])))
        self.assertEqual([x[0] for x in r],[a,b]); self.assertEqual(r[1][1:], [50000,51000,49000,50500,1])
    def test_invalid_candle(self):
        r=row(m.ex.ms('2024-01-01')); r[2]=1
        with self.assertRaises(ValueError): list(e.parse_archive(archive([r])))
    def test_checksum_and_cache(self):
        raw=archive([row(m.ex.ms('2024-01-01'))]); name='test.zip'; url='https://example.com/'+name
        checksum=(hashlib.sha256(raw).hexdigest()+'  '+name).encode()
        with tempfile.TemporaryDirectory() as d:
            p=Path(d); self.assertEqual(e.verified_zip(url,p,lambda u: checksum if u.endswith('.CHECKSUM') else raw)[0],raw)
            self.assertEqual(e.verified_zip(url,p,lambda _: self.fail('Unexpected fetch'))[0],raw)
            (p/name).write_bytes(b'bad')
            with self.assertRaises(ValueError): e.verified_zip(url,p)
    def test_download_and_gap(self):
        start=m.ex.ms('2025-01-01'); end=start+2*e.BAR
        def reader_for(rows):
            raw=archive(rows)
            return lambda u: (hashlib.sha256(raw).hexdigest()+'  '+u.rsplit('/',1)[1].removesuffix('.CHECKSUM')).encode() if u.endswith('.CHECKSUM') else raw
        with tempfile.TemporaryDirectory() as d:
            p=Path(d); e.download(start,end,p/'ok.json',p/'cache',reader_for([row((start+i*e.BAR)*1000) for i in range(3)]))
            result=json.loads((p/'ok.json').read_text()); self.assertEqual(len(result['candles']['BTCUSDT']),3)
            with self.assertRaises(ValueError): e.download(start,end,p/'bad.json',p/'cache2',reader_for([row(start*1000),row(end*1000)]))
            self.assertFalse((p/'bad.json').exists())
    def test_known_warmup_outage(self):
        a,b=e.KNOWN_WARMUP_GAP; start=a-e.BAR
        before=row(start); after=row(b); after[1:5]=[60000,61000,59000,60500]
        raw=archive([before,after])
        def reader(u):
            return (hashlib.sha256(raw).hexdigest()+'  '+u.rsplit('/',1)[1].removesuffix('.CHECKSUM')).encode() if u.endswith('.CHECKSUM') else raw
        with tempfile.TemporaryDirectory() as d:
            p=Path(d); e.download(start,b,p/'ok.json',p/'cache',reader)
            result=json.loads((p/'ok.json').read_text()); rows=result['candles']['BTCUSDT']
            self.assertEqual(len(rows),7)
            self.assertEqual(rows[1:6],[[t,50500,50500,50500,50500,0.] for t in range(a,b,e.BAR)])
            self.assertEqual(rows[-1],after[:6])
            self.assertEqual(result['warmup_gaps'][0]['bars'],5)
    def test_only_exact_internal_warmup_gap(self):
        a,b=e.KNOWN_WARMUP_GAP
        for rows,start,end in [([],a,b),([row(a-e.BAR)],a,b+e.BAR),([row(a-e.BAR)],a,b-e.BAR),([row(a)],a,b)]:
            with self.assertRaises(ValueError): e.fill_known_warmup_gap(rows,start,end)

    def test_fixed_configs(self):
        f=manifest(); f['selected']['band']['config']['fast']=95
        x=e.configs(f); self.assertEqual(len(x),14); self.assertEqual(x['band-optimized'][1]['fast'],95)
        self.assertEqual(x['band-baseline'][1]['fast'],50)
        f['trials_per_family']=250
        with self.assertRaises(ValueError): e.configs(f)
    def test_compare_real_engine(self):
        a=synthetic(); a.digest='a'; b=m.Data(a.start,a.opens*1.01,a.closes*1.01,a.daily*1.01,'b')
        results=e.compare(a,b,manifest(),(('test','2024-01-01','2024-01-03'),))
        self.assertEqual(len(results),14)
        for r in results.values():
            self.assertAlmostEqual(r['delta_pp']['base']['test'],r['binance']['base']['test']['returnUSDTpct']-r['bybit']['base']['test']['returnUSDTpct'])
        self.assertAlmostEqual(results['holdBTC-baseline']['delta_pp']['base']['test'],0.,places=8)
        with self.assertRaises(ValueError): e.compare(a,a,manifest())
        b.start+=e.BAR
        with self.assertRaises(ValueError): e.compare(a,b,manifest())

if __name__=='__main__': unittest.main()
