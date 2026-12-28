import unittest
import pandas as pd
from adaptive_backtest import Strategy, simulate, SLEEVES, CONTROLS, CANDIDATE
from catboost_backtest import INITIAL_BTC, BAR, DAY, ms, simulate as baseline_sim


def row(slow,fast): return {'ema50_200':slow,'close_ema50':fast,'vol_20d':.03}

class AdaptiveTest(unittest.TestCase):
    def test_initial_capital(self):
        s=Strategy(SLEEVES,50000)
        self.assertEqual(s.totals(50000),(INITIAL_BTC,0.,55.))
        self.assertEqual([a.btc for a in s.accounts],[.00055,.00055])

    def test_disagreement_and_costs(self):
        s=Strategy(SLEEVES,50000)
        s.decide(row(.01,-.03),50000,True)
        self.assertEqual(s.accounts[0].btc,.00055)
        self.assertEqual(s.accounts[1].btc,0.)
        self.assertGreater(s.accounts[1].fees,0.)
        self.assertLess(s.totals(50000)[2],55.)
        self.assertEqual(s.levels,{'0':0,'1':1,'2':0})
        s.decide(row(.01,0.),50000,False)
        self.assertFalse(s.accounts[1].target)
        self.assertEqual(s.accounts[1].buys,0)
        s.decide(row(.01,.03),45000,False)
        self.assertEqual(s.accounts[1].buys,1)
        self.assertEqual(s.accounts[0].buys,0)

    def test_bear_both_and_no_transfer(self):
        s=Strategy(SLEEVES,50000)
        s.decide(row(-.01,-.04),50000,True)
        self.assertEqual(sum(a.sells for a in s.accounts),2)
        self.assertEqual(s.totals(40000)[0],0.)
        self.assertAlmostEqual(s.accounts[0].cash,s.accounts[1].cash)
        s.decide(row(.01,-.04),40000,False)
        self.assertGreater(s.accounts[0].btc,0.)
        self.assertEqual(s.accounts[1].btc,0.)
        self.assertGreater(s.accounts[1].cash,0.)

    def test_aggregate_drawdown(self):
        s=Strategy(SLEEVES,50000)
        s.decide(row(.01,-.03),50000,True)
        v=s.mark(25000)
        self.assertAlmostEqual(s.dd,100*(1-v/55.))
        self.assertLess(s.dd,26)
        self.assertGreater(s.dd,25)

    def test_minimum_per_sleeve(self):
        s=Strategy(SLEEVES,1000)
        s.decide(row(-.01,-.04),1000,True)
        self.assertEqual(sum(a.sells for a in s.accounts),0)
        self.assertEqual(sum(a.skips for a in s.accounts),2)
        self.assertEqual(s.totals(1000)[0],INITIAL_BTC)

    def test_terminal_and_baseline_parity(self):
        start,stop='2024-01-01','2024-01-03'; lo,hi=ms(start),ms(stop)
        bars=[(t,50000. if t<lo+DAY else 40000.) for t in range(lo,hi+1,BAR)]
        f=pd.DataFrame([row(.01,-.03),row(.01,-.03),row(-.01,.03)],index=pd.to_datetime([lo,lo+DAY,hi],unit='ms',utc=True))
        got={a['name']:a for a in simulate(bars,f,start,stop)['results']}
        prior={a['name']:a for a in baseline_sim(bars,f,{lo:'bull',lo+DAY:'bull'},start,stop)['results']}
        self.assertEqual(set(got),set(CONTROLS)|{CANDIDATE})
        for n in CONTROLS:
            for key in ['finalUSDT','maxDrawdownUSDTpct','feesUSDT','buys','sells']:
                self.assertAlmostEqual(got[n][key],prior[n][key])
        self.assertEqual(got[CANDIDATE]['sells'],1)
        self.assertEqual(got[CANDIDATE]['buys'],0)
        self.assertAlmostEqual(got[CANDIDATE]['finalUSDT'],(got['crossEMA50_200']['finalUSDT']+got['priceEMA50Band']['finalUSDT'])/2)
        with self.assertRaises(ValueError): simulate(bars[:-1],f,start,stop)

if __name__=='__main__': unittest.main()
