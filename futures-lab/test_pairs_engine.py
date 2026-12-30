import unittest,tempfile
from pathlib import Path
from unittest.mock import patch
import numpy as np
import pairs_engine as p
from portfolio_engine import Wallet
from futures_backtest import BAR,DAY,Costs

class PairsTests(unittest.TestCase):
    def cost(self,step=.1):return Costs(qty_step=step,min_notional=5,fee=0,slip=0)
    def wallet(self,step=.1):return Wallet({'X':self.cost(step),'Y':self.cost(step)},50,2)
    def test_pair_no_directional_profit_equal_move(self):
        w=self.wallet();self.assertTrue(p.open_pair(w,{'X':10,'Y':10},{'X':1,'Y':-1},1.5));self.assertAlmostEqual(w.net({'X':11,'Y':11}),50);p.close_pair(w,{'X':12,'Y':12});self.assertAlmostEqual(w.cash,50)
    def test_atomic_minimum_and_imbalance(self):
        w=self.wallet(1);self.assertFalse(p.open_pair(w,{'X':80,'Y':10},{'X':1,'Y':-1},1.5));self.assertEqual(w.cash,50);self.assertFalse(any(a.side for a in w.a.values()))
        self.assertFalse(p.open_pair(w,{'X':19,'Y':10},{'X':1,'Y':-1},1.5));self.assertEqual(w.cash,50)
    def test_funding_signed_and_adverse(self):
        w=self.wallet();op={'X':10,'Y':10};p.open_pair(w,op,{'X':1,'Y':-1},1.5);p.settle(w,op,{'X':.01,'Y':.01},'base');self.assertAlmostEqual(w.net(op),50);p.settle(w,op,{'X':0.,'Y':0.},'stress');self.assertLess(w.net(op),50)
    def test_liquidation_closes_survivor(self):
        w=self.wallet();p.open_pair(w,{'X':10,'Y':10},{'X':1,'Y':-1},1.5);self.assertEqual(p.liquidation(w,{'X':4,'Y':10},{'X':4,'Y':10}),1);self.assertFalse(any(a.side for a in w.a.values()));self.assertLess(w.cash,50)
    def test_features_no_future_and_flat(self):
        n=100*96+1;t=np.arange(n)*BAR;x=np.column_stack([t,np.ones((n,4))*10]);y=x.copy();x[:,4]+=np.sin(np.arange(n)/96)*.2
        a=p.features(x,y,30);x[70*96:,4]*=2;b=p.features(x,y,30);self.assertEqual({k:v for k,v in a.items() if k<=70*DAY},{k:v for k,v in b.items() if k<=70*DAY});self.assertTrue(all(v is None for v in p.features(y,y,30).values()))
    def markets(self,days=4):
        c=self.cost();return {s:dict(first=0,costs={'base':c,'stress':c},rows=[(k*BAR,10.,10.,10.,10.,10.,10.,10.,10.,None) for k in range(days*96+1)]) for s in ('X','Y')}
    def test_entry_exit_and_no_funding_at_entry(self):
        m=self.markets();m['X']['rows'][0]=(*m['X']['rows'][0][:-1],.5)
        r=p.simulate(m,('X','Y'),0,3*DAY,{0:-2.1,DAY:-1,2*DAY:.1},2,1.5,50,'base');self.assertEqual((r['opens'],r['closes'],r['fills']),(1,1,4));self.assertAlmostEqual(r['finalUSDT'],50);self.assertEqual(r['fundingNetPaid'],0);self.assertEqual(len(r['dailyEquity']),3)
    def test_stop_blocks_until_neutral(self):
        m=self.markets(6);r=p.simulate(m,('X','Y'),0,6*DAY,{0:-2.2,DAY:-4.1,2*DAY:-2.2,3*DAY:.1,4*DAY:-2.2,5*DAY:0},2,1.5,50,'base');self.assertEqual((r['opens'],r['stopExits']),(2,1));self.assertFalse(p.good(r))
    def test_report_matrix(self):
        n=100*96+1;tr=np.array([[k*BAR,10,10,10,10,1,10] for k in range(n)],float);c=self.cost();
        def load(path,s):return tr,tr[:,:5],{},s,{},.1,{'base':c,'stress':c}
        with tempfile.TemporaryDirectory() as td,patch.object(p,'load_asset',side_effect=load):
            out=Path(td)/'out.json';r=p.run(out,periods=(('continuous','1970-04-10','1970-04-11'),),expected={s:s for s in p.SYMBOLS});self.assertEqual(r['totalRuns'],96);self.assertEqual(len(r['summary']),48);self.assertTrue(out.exists());self.assertTrue(out.with_suffix('.summary.json').exists());self.assertFalse(any(x['allPeriodsBoth'] for x in r['summary']))
if __name__=='__main__':unittest.main()
