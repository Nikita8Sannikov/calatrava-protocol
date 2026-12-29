import unittest
import numpy as np
import statistical_selection as s
from replay_v02 import simulate_daily
from futures_historical import simulate_historical
from futures_backtest import BAR,DAY,Costs

class StatisticalTests(unittest.TestCase):
    def test_returns_initial_and_bankruptcy(self):
        np.testing.assert_allclose(s.returns([50,55,0,0]),[.1,-1,0]);
        with self.assertRaises(ValueError):s.returns([50,0,1])
    def test_sharpe_constant(self):
        self.assertEqual(s.sharpe(np.zeros(10)),0)
        self.assertIsNone(s.dsr(np.zeros(10),0))
    def test_dsr_hurdle(self):
        x=np.tile([.01,-.005,.008,-.001],100)
        self.assertGreater(s.dsr(x,0),s.dsr(x,.5))
        self.assertGreater(s.hurdle([-.1,0,.1],100),s.hurdle([-.1,0,.1],10))
    def test_pbo_consistent_winner(self):
        x=np.tile([[.02,-.01],[.01,.02],[-.005,-.02],[.02,.01]],(32,1))
        q=s.pbo(x);self.assertEqual(q['splits'],70);self.assertEqual(q['strictBelowMedian'],0)
    def test_pbo_ties(self):
        q=s.pbo(np.zeros((32,3)));self.assertEqual(q['strictBelowMedian'],0);self.assertEqual(q['atOrBelowMedian'],1)
        self.assertIsNone(s.pbo(np.zeros((32,1))))
    def test_bootstrap_constant_and_determinism(self):
        x=np.full((120,2),.001);a=s.bootstrap(x,20,200);self.assertEqual(a,s.bootstrap(x,20,200));self.assertAlmostEqual(a[0]['simultaneousLower95Pct'],36.5)
    def test_bootstrap_same_paths(self):
        x=np.tile([.02,-.01,.001],40);a=s.bootstrap(np.column_stack([x,x]),10,200);self.assertEqual(a[0],a[1])
    def test_daily_alignment(self):
        r=dict(initialUSDT=50,finalUSDT=60,dailyEquity=[[DAY,55],[2*DAY,60]])
        np.testing.assert_allclose(s.daily(r)[2],[.1,5/55]);r['dailyEquity'][1][0]=3*DAY
        with self.assertRaises(ValueError):s.daily(r)
    def test_walkforward_future_invariance(self):
        k=[('a',),('b',)];dates=np.arange(1,9)*DAY+1735689600000-4*DAY
        a=np.array([[.02,-.01],[.01,.02],[-.005,-.02],[.02,.01]]*2);b=a.copy();reset={}
        for p in s.PERIODS[1:]:
            for kk in k:
                for c in ('base','stress'):reset[(kk,p,c)]={'returnPct':2.,'fills':1,'liquidations':0}
        w=s.walkforward(k,[a,b],dates,reset);a[4:]*=-100;b[4:]*=100
        self.assertEqual(w[0],s.walkforward(k,[a,b],dates,reset)[0])
    def test_v02_daily_replay_parity(self):
        rows=[];states={0:1,DAY:-1};cost=Costs(fee=.00055,slip=.0005,mm=.005,min_notional=0,qty_step=.00001)
        for t in range(0,2*DAY,BAR):
            p=100+t/DAY*3;rows.append((t,p,p+1,p-1,p,p,p+1,p-1,p,.0001 if t%(8*3600000)==0 else None))
        for c in ('base','stress','bridge'):
            a=simulate_daily(rows,(107,107),states,'long-short',3,.25,c,cost=cost);d=a.pop('dailyEquity');b=simulate_historical(rows,(107,107),states,'long-short',3,.25,c,cost=cost)
            self.assertEqual(a,b);self.assertEqual([t for t,_ in d],[DAY,2*DAY]);self.assertEqual(d[-1][1],b['finalUSDT'])
    def test_v02_liquidation_parity(self):
        rows=[(t,100,101,99,100,100,101,70 if t==BAR else 99,100,None) for t in range(0,DAY,BAR)]
        c=Costs(min_notional=0,qty_step=.00001);a=simulate_daily(rows,(100,100),{0:1},'long-flat',10,1,'base',cost=c);a.pop('dailyEquity');b=simulate_historical(rows,(100,100),{0:1},'long-flat',10,1,'base',cost=c);self.assertEqual(a,b);self.assertEqual(a['liquidations'],1)

if __name__=='__main__':unittest.main()
