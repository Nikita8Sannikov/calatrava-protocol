import unittest
import pandas as pd
import adaptive_backtest as adaptive
import catboost_backtest as ex
import exit_backtest as exits
import sizing_backtest as sizing
import robustness_backtest as robust
import risk_backtest as risk

BULL={'ema50_200':.1,'close_ema50':.1,'vol_20d':.04}
BEAR={'ema50_200':-.1,'close_ema50':-.1,'vol_20d':.04}

class RiskTest(unittest.TestCase):
    def test_cap_rebalances_even_inside_deadband(self):
        s=risk.RiskStrategy('priceEMA50Band',50000,False,False,.8)
        s.step(BULL,50000,None)
        a=s.accounts[0]
        self.assertAlmostEqual(a.btc*50000/s.totals(50000)[2],.8,places=4)
        s.step(BULL,60000,60000)
        self.assertEqual(a.sells,2)
        self.assertAlmostEqual(a.btc*60000/s.totals(60000)[2],.8,places=4)
        self.assertEqual(s.cap_misses,0)

    def test_cap_miss_under_minimum(self):
        s=risk.RiskStrategy('priceEMA50Band',50000,False,False,.8)
        with robust.costs(robust.SCENARIOS['combined_stress']):
            s.step(BULL,50000,None)
            s.step(BULL,51000,51000)
        self.assertEqual(s.cap_checks,2)
        self.assertEqual(s.cap_misses,1)
        self.assertEqual(s.accounts[0].sells,1)

    def test_stop_and_lock(self):
        s=risk.RiskStrategy('priceEMA50Band',50000,True,True,.8)
        s.step(BULL,50000,None)
        a=s.accounts[0]
        self.assertAlmostEqual(a.btc*50000/s.totals(50000)[2],.5,places=4)
        s.step(None,45000,48000) # opening gap alone is not a stop signal
        self.assertEqual(s.risk_signals,0)
        s.step(None,47000,47000)
        self.assertEqual(s.risk_exits,1)
        self.assertTrue(s.locked)
        self.assertLess(a.btc,1e-8)
        s.step(BULL,51000,51000)
        self.assertEqual(a.buys,0)
        s.step(BEAR,51000,51000)
        s.step(BULL,51000,51000)
        self.assertEqual(a.buys,1)
        self.assertAlmostEqual(s.entry,51000,places=2)

    def test_entry_reference_weighted_on_add(self):
        s=risk.RiskStrategy('priceEMA50Band',50000,True,True,1.)
        s.step(BULL,50000,None)
        a=s.accounts[0];old=a.btc
        s.step({**BULL,'vol_20d':.02},55000,55000)
        self.assertGreater(a.btc,old)
        expected=(old*50000+(a.btc-old)*55000)/a.btc
        self.assertAlmostEqual(s.entry,expected)
        before_sell=a.btc
        s.step(BULL,55000,55000)
        self.assertLess(a.btc,before_sell) # sale reference preserved
        self.assertAlmostEqual(s.entry,expected)

    def test_pending_exit_blocks_rebalance(self):
        s=risk.RiskStrategy('priceEMA50Band',50000,True,True,.8)
        a=s.accounts[0];a.btc=.00005;a.cash=50.
        with robust.costs(robust.SCENARIOS['combined_stress']):
            s.step(BULL,45000,45000)
            self.assertTrue(s.pending)
            self.assertEqual(a.buys,0)
            s.step(BULL,120000,120000)
            self.assertFalse(s.pending)
            self.assertTrue(s.locked)
            self.assertEqual(s.risk_exits,1)
            self.assertEqual(a.buys,0)

    def test_parity_and_terminal(self):
        lo=ex.ms('2024-01-01');hi=lo+2*ex.DAY
        rows=[(t,50000 if t<hi else 30000,None if t==lo else 50000) for t in range(lo,hi+1,ex.BAR)]
        features=pd.DataFrame([BULL,BEAR],index=pd.date_range('2024-01-01',periods=2,tz='UTC'))
        for costs in risk.SCENARIOS.values():
            with robust.costs(costs):
                got={x['name']:x for x in risk.simulate(rows,features,'2024-01-01','2024-01-03')['results']}
                self.assertEqual(len(got),18)
                old=sizing.simulate([(t,p) for t,p,c in rows],features,'2024-01-01','2024-01-03')
                for x in old['results']:
                    if x['name'] in got:self.assertEqual(x,got[x['name']])
                for x in exits.simulate(rows,features,'2024-01-01','2024-01-03')['results']:
                    if x['name'] in got:self.assertEqual(x,got[x['name']])
                self.assertEqual(got['priceEMA50Band+vol2+stop5']['riskExits'],0)

    def test_bad_input(self):
        with self.assertRaises(ValueError):risk.simulate([],None,'2024-01-01','2024-01-02')
        with self.assertRaises(ValueError):risk.RiskStrategy('priceEMA50Band',50000,True,True,1.1)
        with self.assertRaises(ValueError):sizing.rebalance(ex.Account(),50000,.5,deadband=-1)

if __name__=='__main__':unittest.main()
