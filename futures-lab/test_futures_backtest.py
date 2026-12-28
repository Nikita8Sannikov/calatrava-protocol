import unittest
from dataclasses import replace
import numpy as np
from futures_backtest import Account, Costs, simulate, daily_signals, BAR, DAY, FUND

C=Costs(fee=0,slip=0,mm=.005,funding=0,min_notional=0,qty_step=.00001)
def row(t,o,h=None,l=None,c=None): return (t,o,h if h is not None else o,l if l is not None else o,c if c is not None else o)
class FuturesTests(unittest.TestCase):
    def test_long_and_short(self):
        for side,p in ((1,110),(-1,90)):
            a=Account(2,1,C);self.assertTrue(a.open(side,100));a.close(p);self.assertAlmostEqual(a.cash,60)
    def test_isolated_liquidation(self):
        a=Account(10,.25,C);a.open(1,100);self.assertFalse(a.liquidation(95));self.assertTrue(a.liquidation(90));self.assertAlmostEqual(a.cash,37.5);self.assertEqual(a.liquidations,1)
    def test_short_liquidation(self):
        a=Account(20,1,C);a.open(-1,100);self.assertFalse(a.liquidation(103));self.assertTrue(a.liquidation(105));self.assertAlmostEqual(a.cash,0)
    def test_intrabar_liquidation_even_recovery(self):
        r=simulate([row(0,100,101,89,100)],100,{0:1},'long-flat',10,1,C)
        self.assertEqual(r['liquidations'],1);self.assertAlmostEqual(r['finalUSDT'],0);self.assertAlmostEqual(r['maxDrawdownPct'],100)
    def test_gap_before_exit(self):
        r=simulate([row(0,100),row(DAY,85)],85,{0:1,DAY:-1},'long-flat',10,1,C)
        self.assertEqual(r['liquidations'],1);self.assertEqual(r['closes'],0)
    def test_no_reentry_same_signal(self):
        r=simulate([row(0,100,100,89,100),row(DAY,100),row(2*DAY,100),row(3*DAY,100)],100,{0:1,DAY:1,2*DAY:-1,3*DAY:1},'long-flat',10,.25,C)
        self.assertEqual(r['liquidations'],1);self.assertEqual(r['opens'],2)
    def test_funding(self):
        c=replace(C,funding=.01)
        for side,expected in ((1,49),(-1,51)):
            a=Account(2,1,c);a.open(side,100);a.fund(100);self.assertAlmostEqual(a.net(100),expected)
        a=Account(2,1,replace(c,adverse_funding=True));a.open(-1,100);a.fund(100);self.assertAlmostEqual(a.net(100),49)
    def test_no_funding_before_open(self):
        c=replace(C,funding=.01);r=simulate([row(0,100),row(FUND,100)],100,{0:1},'long-flat',2,1,c);self.assertAlmostEqual(r['fundingNetPaid'],1)
    def test_minimum_and_fees(self):
        a=Account(1,1,Costs());self.assertFalse(a.open(1,50_000));self.assertEqual(a.cash,50)
        a=Account(3,1,Costs());self.assertTrue(a.open(1,50_000));self.assertGreaterEqual(a.cash,0);self.assertLess(a.net(50_000),50);v=a.net(50_000);a.close(50_000);self.assertAlmostEqual(a.cash,v)
    def test_target_only_after_observation(self):
        r=simulate([row(0,100,300,100,160)],160,{0:1},'long-flat',10,1,C)
        self.assertTrue(r['reached300Within7d']);self.assertAlmostEqual(r['first6xDays'],1/96)
    def test_signal_future_invariance(self):
        n=205*96; t=np.arange(n)*BAR; p=100+np.arange(n)*.001
        a=np.stack([t,p,p,p,p,np.ones(n)],axis=1); b=a.copy();b[-96:,1:5]*=.5
        x,y=daily_signals(a),daily_signals(b)
        for k in x:
            self.assertTrue(x[k]);self.assertEqual({t:v for t,v in x[k].items() if t<205*DAY},{t:v for t,v in y[k].items() if t<205*DAY})
if __name__=='__main__': unittest.main()
