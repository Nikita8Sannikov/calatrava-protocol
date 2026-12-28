import json
from pathlib import Path
import tempfile
import unittest
import pandas as pd
import adaptive_backtest as adaptive
import catboost_backtest as execution
from robustness_backtest import costs, compare, load, SCENARIOS

class RobustnessTest(unittest.TestCase):
    def fixture(self):
        lo=execution.ms('2024-01-01'); hi=lo+2*execution.DAY
        rows=[(t,50000. if t<lo+execution.DAY else 40000.) for t in range(lo,hi+1,execution.BAR)]
        f=pd.DataFrame({'ema50_200':[-.01,.01], 'close_ema50':[-.04,.04], 'vol_20d':[.03,.03]},index=pd.to_datetime([lo,lo+execution.DAY],unit='ms',utc=True))
        return rows,f,(('sample','2024-01-01','2024-01-03'),)
    def test_base_parity_and_stress(self):
        rows,f,p=self.fixture();r=compare(rows,f,p)
        self.assertEqual(r['base']['sample'],adaptive.simulate(rows,f,p[0][1],p[0][2]))
        for n in ('crossEMA50_200','adaptiveTwoSleeves','holdUSDT'):
            a=next(x for x in r['base']['sample']['results'] if x['name']==n)
            b=next(x for x in r['combined_stress']['sample']['results'] if x['name']==n)
            self.assertLess(b['finalUSDT'],a['finalUSDT'])
        for s in r.values():
            self.assertAlmostEqual(next(x['finalUSDT'] for x in s['sample']['results'] if x['name']=='holdBTC'),44.)
    def test_restoration_even_on_error(self):
        orig=(execution.FEE,execution.MIN_ORDER,adaptive.MIN_ORDER)
        with self.assertRaises(RuntimeError):
            with costs(SCENARIOS['combined_stress']):
                self.assertEqual((execution.FEE,execution.MIN_ORDER,adaptive.MIN_ORDER),(.002,5.,5.))
                raise RuntimeError('test')
        self.assertEqual((execution.FEE,execution.MIN_ORDER,adaptive.MIN_ORDER),orig)
    def test_bad_costs(self):
        with self.assertRaises(ValueError):
            with costs(dict(SCENARIOS['base'],fee=-1)): pass
    def test_minimum_applies_to_each_sleeve(self):
        with costs(SCENARIOS['minimum_5']):
            s=adaptive.Strategy(adaptive.SLEEVES,8000.)
            s.decide({'ema50_200':-.01,'close_ema50':-.04},8000.,True)
            self.assertEqual(sum(a.skips for a in s.accounts),2)
            self.assertEqual(sum(a.sells for a in s.accounts),0)
    def test_loader_terminal_and_no_future(self):
        end='2024-01-03';hi=execution.ms(end);lo=hi-2*execution.DAY
        rows=[[t,100.,101.,99.,100.,1.] for t in range(lo,hi+execution.BAR,execution.BAR)]
        with tempfile.TemporaryDirectory() as d:
            p=Path(d)/'data.json'
            def write(r): p.write_text(json.dumps({'version':1,'candles':{'BTCUSDT':r}}))
            write(rows);a,f,h=load(p,end)
            self.assertEqual(a[-1],(hi,100.));self.assertEqual(len(f),2)
            write(rows+[[hi+execution.BAR,200.,201.,199.,200.,1.]])
            b,g,j=load(p,end);self.assertEqual((a,h),(b,j));pd.testing.assert_frame_equal(f,g)
            write(rows[:-1]);self.assertRaises(ValueError,load,p,end)
            write(rows[:1]+rows[2:]);self.assertRaises(ValueError,load,p,end)

if __name__=='__main__': unittest.main()
