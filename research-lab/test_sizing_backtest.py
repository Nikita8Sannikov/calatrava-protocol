import unittest
import pandas as pd
import sizing_backtest as sizing
import adaptive_backtest as adaptive
import catboost_backtest as ex
import robustness_backtest as robustness

BULL={'ema50_200':.1,'close_ema50':.1,'vol_20d':.04}
BEAR={'ema50_200':-.1,'close_ema50':-.1,'vol_20d':.04}

class SizingTest(unittest.TestCase):
    def test_allocation(self):
        self.assertEqual(sizing.allocation('fixed50',BULL,True),.5)
        self.assertEqual(sizing.allocation('vol2',BULL,True),.5)
        self.assertEqual(sizing.allocation('vol2',{'vol_20d':.01},True),1.)
        self.assertEqual(sizing.allocation('vol2',{'vol_20d':0},True),1.)
        self.assertEqual(sizing.allocation('vol2',BULL,False),0.)
        with self.assertRaises(ValueError): sizing.allocation('vol2',{'vol_20d':float('nan')},True)

    def test_partial_sale_and_buy_costs(self):
        a=ex.Account(peak=55.)
        self.assertTrue(sizing.rebalance(a,50000,.5))
        self.assertAlmostEqual(a.btc*50000/(a.cash+a.btc*50000),.5,places=4)
        self.assertGreater(a.fees,0)
        self.assertLess(a.cash+a.btc*50000,55.)
        self.assertTrue(sizing.rebalance(a,50000,.8))
        self.assertAlmostEqual(a.btc*50000/(a.cash+a.btc*50000),.8,places=4)
        self.assertEqual((a.buys,a.sells),(1,1))
        self.assertGreaterEqual(a.cash,0.)

    def test_deadband_and_full_exit(self):
        a=ex.Account(peak=55.)
        sizing.rebalance(a,50000,.5)
        self.assertFalse(sizing.rebalance(a,50000,.55))
        self.assertTrue(sizing.rebalance(a,50000,0.))
        self.assertLess(a.btc,1e-8)
        self.assertTrue(sizing.rebalance(a,50000,1.))
        self.assertLess(a.cash,.001)

    def test_minimum_order_and_stress(self):
        a=ex.Account(peak=55.)
        with robustness.costs(robustness.SCENARIOS['combined_stress']):
            self.assertFalse(sizing.rebalance(a,50000,.95))
            self.assertTrue(sizing.rebalance(a,50000,.5))
            self.assertGreater(a.fees,.05)
            a=ex.Account(btc=.00005,peak=2.5,peak_btc=.00005)
            self.assertFalse(sizing.rebalance(a,50000,0.))
            self.assertEqual(a.skips,1)
            self.assertEqual(a.btc,.00005)

    def test_hysteresis_and_no_lookahead(self):
        s=sizing.SizedStrategy('priceEMA50Band',50000,'vol2')
        s.decide(BEAR,50000,True)
        self.assertFalse(s.accounts[0].target)
        s.decide({'close_ema50':0.,'vol_20d':.04},50000,False)
        self.assertEqual(s.accounts[0].buys,0)
        s.decide(BULL,50000,False)
        self.assertEqual(s.accounts[0].buys,1)
        self.assertAlmostEqual(s.totals(50000)[0]*50000/s.totals(50000)[2],.5,places=4)

    def test_parity_and_no_terminal_trade(self):
        lo=ex.ms('2024-01-01');hi=lo+2*ex.DAY
        rows=[(t,50000 if t<hi else 30000) for t in range(lo,hi+1,ex.BAR)]
        f=pd.DataFrame([BULL,BULL],index=pd.date_range('2024-01-01',periods=2,tz='UTC'))
        for costs in sizing.SCENARIOS.values():
            with robustness.costs(costs):
                got={x['name']:x for x in sizing.simulate(rows,f,'2024-01-01','2024-01-03')['results']}
                for x in adaptive.simulate(rows,f,'2024-01-01','2024-01-03')['results']:
                    self.assertEqual(got[x['name']],x)
                self.assertEqual(len(got),12)
                self.assertEqual(got['priceEMA50Band+fixed50']['sells'],1)
                self.assertEqual(got['priceEMA50Band+fixed50']['buys'],0)
                self.assertGreater(got['priceEMA50Band+fixed50']['maxDrawdownUSDTpct'],19.)

    def test_gap_rejected(self):
        with self.assertRaises(ValueError): sizing.simulate([],None,'2024-01-01','2024-01-02')

if __name__=='__main__': unittest.main()
