import unittest, tempfile, json, copy
from pathlib import Path
from unittest.mock import patch
from dated_carry import *

class DatedCarryTests(unittest.TestCase):
    def fixture(self):
        t=ms('2025-03-14T08:00:00Z');e=t+7*DAY
        c=dict(symbol='SOLUSDT-21MAR25',asset='SOL',expiry=e,settlement=100.,step=.01,minimum=.01,notional=5.,maximum=200.,start=t)
        def bar(k,p):return [t+k*BAR,p,p,p,p,10000.,1000000.]
        n=672;trade=[bar(k,102.) for k in range(n)];mark=[bar(k,102.)[:5] for k in range(n)];spot=[bar(k,100.) for k in range(n+1)]
        return c,trade,mark,spot,(.001,5.,.001)
    def test_settlement_no_double_count(self):
        c,t,m,s,r=self.fixture();z=Cost(0,0,0,0,.005,.10);a=one(c,t,m,s,r,500.,.9,.01,z)
        self.assertEqual(a['status'],'settled');self.assertAlmostEqual(a['finalUSDT'],500+2*a['quantity']);self.assertLessEqual(a['quantity']*202,450)
        s[-1][1]=101.;b=one(c,t,m,s,r,500.,.9,.01,z);self.assertAlmostEqual(b['finalUSDT']-a['finalUSDT'],a['quantity'])
    def test_costs_and_minimum(self):
        c,t,m,s,r=self.fixture();a=one(c,t,m,s,r,50.,.9,.01,COSTS['base']);self.assertEqual(a['status'],'settled');self.assertGreater(a['fees'],0);self.assertGreater(a['slippage'],0)
        c['step']=c['minimum']=1.;b=one(c,t,m,s,r,50.,.9,.01,COSTS['base']);self.assertEqual(b['status'],'minimum');self.assertEqual(b['finalUSDT'],50)
    def test_previous_bar_and_liquidity(self):
        c,t,m,s,r=self.fixture();a=one(c,t,m,s,r,50.,.9,.03,COSTS['base']);self.assertEqual(a['status'],'no-signal');t[1][4]=200.;b=one(c,t,m,s,r,50.,.9,.03,COSTS['base']);self.assertEqual(b['status'],'no-signal')
        t[0][6]=0.;self.assertEqual(one(c,t,m,s,r,50.,.9,.01,COSTS['base'])['status'],'liquidity')
    def test_guard_liquidation(self):
        c,t,m,s,r=self.fixture();m[3][2]=190.;t[3][2]=190.;a=one(c,t,m,s,r,50.,.9,.01,COSTS['base']);self.assertEqual(a['status'],'guard');self.assertEqual(a['liquidations'],0)
        m[3][2]=210.;t[3][2]=210.;a=one(c,t,m,s,r,50.,.9,.01,COSTS['base']);self.assertEqual(a['status'],'liquidation');self.assertEqual(a['liquidations'],1)
    def test_alignment_and_period(self):
        c,t,m,s,r=self.fixture();s[4][0]+=1
        with self.assertRaises(ValueError):one(c,t,m,s,r,50.,.9,.01,COSTS['base'])
        s[4][0]-=1;a=simulate([(c,t,m)],s,r,c['start'],c['expiry'],50.,.9,.01,COSTS['base']);self.assertEqual(a['opens'],0)
        a=simulate([(c,t,m)],s,r,c['start'],c['expiry']+BAR,50.,.9,.01,COSTS['base']);self.assertEqual(a['opens'],1)
        with self.assertRaises(ValueError):simulate([(c,t,m),(c,t,m)],s,r,c['start'],c['expiry']+BAR,50.,.9,.01,COSTS['base'])
    def test_peak_carries(self):
        c,t,m,s,r=self.fixture();a=one(c,t,m,s,r,50.,.9,.03,COSTS['base'],100.);self.assertEqual(a['maxDrawdownPct'],50.);self.assertEqual(a['peakEquity'],100.)
    def test_download_cache(self):
        c,t,m,s,r=self.fixture();calls=[]
        def get(endpoint,**params):
            calls.append(endpoint);rows=m if 'mark-price' in endpoint else t;return dict(symbol=c['symbol'],category='linear',list=rows[::-1])
        with tempfile.TemporaryDirectory() as d:
            p=download(c,Path(d),get);self.assertEqual(len(calls),2);download(c,Path(d),get);self.assertEqual(len(calls),2)
            a=json.loads(p.read_text());a['trade'].pop();p.write_text(json.dumps(a))
            with self.assertRaises(ValueError):load(c,Path(d))
    def test_report_grid(self):
        c,t,m,s,r=self.fixture();
        with tempfile.TemporaryDirectory() as d:
            out=Path(d)/'result.json';audit=Path(d)/'audit.json';audit.write_text('{}')
            with patch('dated_carry.catalog',return_value=[c]),patch('dated_carry.load',return_value=(t,m,'hash')),patch('dated_carry.load_spot',side_effect=lambda p,symbol:(s,r,SPOT_HASHES[symbol[:-4]])),patch('dated_carry.PERIODS',(('continuous',c['start'],c['expiry']+BAR),)):
                run(audit,Path(d),Path(d),out)
            j=json.loads(out.read_text());self.assertEqual(j['totalRuns'],96);self.assertEqual(j['approved'],[]);self.assertTrue(out.with_suffix('.summary.json').exists())
