import unittest, math
import numpy as np
from dataclasses import replace
from carver_engine import *
from futures_backtest import Costs

class CarverTests(unittest.TestCase):
    def test_ema(self):
        np.testing.assert_allclose(ema(np.array([1.,2.,3.,4.]),2)[1:], [1.5,2.5,3.5])
    def test_forecast_and_calibration_no_future(self):
        n=460; t=ms('2023-01-01'); x=np.arange(n); c=20000+30*x+1800*np.sin(x/14)+500*np.cos(x/4)
        a=np.zeros((n*96,5));a[:,0]=t+np.arange(n*96)*BAR;a[:,4]=np.repeat(c,96)
        s,f,counts=forecasts(a); b=a.copy(); b[410*96:,4]*=3; s2,f2,_=forecasts(b)
        self.assertEqual(f,f2);self.assertTrue(all(v>=60 for v in counts.values()))
        for day in s:
            if day<=t+410*DAY: self.assertEqual(s[day],s2[day])
        self.assertTrue(all(abs(y)<=20 for v in s.values() for y in v[:2]))
    def test_size(self):
        self.assertAlmostEqual(desired(10,.5,.2,'long-short'),.4)
        self.assertAlmostEqual(desired(5,.5,.2,'long-short'),.2)
        self.assertAlmostEqual(desired(-10,.5,.2,'long-short'),-.4)
        self.assertEqual(desired(-10,.5,.2,'long-flat'),0)
        self.assertEqual(desired(20,.01,.8,'long-short'),CAP)
    def account(self,initial=500): return DynamicAccount(Costs(fee=0,slip=0,min_notional=5),initial)
    def test_no_rounding_up(self):
        a=self.account(50);a.rebalance(.5,50000,False);self.assertEqual(a.qty,0);self.assertEqual(a.risk_skips,1)
    def test_add_reduce_conservation(self):
        a=self.account(); a.rebalance(.5,50000,False);self.assertAlmostEqual(a.qty,.005);self.assertAlmostEqual(a.net(50000),500)
        a.rebalance(1.,50000,False);self.assertAlmostEqual(a.qty,.01);self.assertEqual(a.adds,1)
        a.rebalance(.5,50000,False);self.assertAlmostEqual(a.qty,.005);self.assertEqual(a.reductions,1);self.assertAlmostEqual(a.net(50000),500)
        a.rebalance(0,50000,False);self.assertEqual(a.side,0);self.assertAlmostEqual(a.cash,500)
    def test_weighted_entry_and_realized(self):
        a=self.account();a.add(1,.004,50000);a.add(1,.002,60000);self.assertAlmostEqual(a.entry,53333.3333333,places=5)
        e=a.net(60000);a.reduce(.003,60000);self.assertAlmostEqual(a.net(60000),e);self.assertAlmostEqual(a.qty,.003)
    def test_flip_and_lock(self):
        a=self.account();a.rebalance(.5,50000,False);a.rebalance(-.5,50000,False);self.assertEqual(a.side,-1);self.assertEqual(a.opens,2)
        a.rebalance(.5,50000,True);self.assertEqual(a.side,0)
    def test_buffer(self):
        a=self.account(5000);a.rebalance(.5,50000,False);a.rebalance(.52,50000,False);self.assertAlmostEqual(a.qty,.05);self.assertEqual(a.buffer_skips,1)
    def test_reduce_only_small(self):
        a=DynamicAccount(Costs(fee=0,slip=0,min_notional=100),500);a.add(1,.003,50000);a.reduce(.001,50000);self.assertAlmostEqual(a.qty,.002)
    def test_fee_and_funding(self):
        a=DynamicAccount(Costs(fee=.001,slip=.001,min_notional=5),500);a.add(1,.005,50000);e=a.net(50000);a.historical_fund(50000,.001);self.assertAlmostEqual(a.net(50000),e-.25);a.reduce(a.qty,50000);self.assertAlmostEqual(a.cash,e-.25);self.assertGreater(a.fees,0)
    def test_simulate_mark_liquidates(self):
        t=CAL_END;states={t:(20.,20.,.4)};rows=[]
        for i in range(96): rows.append((t+i*BAR,50000.,50000.,50000.,50000.,50000.,50000.,35000. if i==1 else 50000.,50000.,None))
        r=simulate(rows,(50000.,50000.),states,'ensemble','long-short',.8,Costs(fee=0,slip=0,min_notional=5),'base',500.)
        self.assertEqual(r['liquidations'],1);self.assertEqual(r['opens'],1);self.assertEqual(len(r['dailyEquity']),1);self.assertLess(r['finalUSDT'],500)
    def test_report_smoke(self):
        import tempfile, contextlib, io, json
        from unittest.mock import patch
        import carver_engine as engine
        from pathlib import Path
        n=367; t=ms('2023-01-01'); x=np.arange(n); c=20000+30*x+1800*np.sin(x/14)+500*np.cos(x/4)
        a=np.zeros((n*96+1,7));a[:,0]=t+np.arange(len(a))*BAR
        a[:,1:5]=np.repeat(np.r_[c,c[-1]],96)[:len(a),None]
        rules={'instrument':{'lotSizeFilter':{'qtyStep':'0.001','minOrderQty':'0.001','minNotionalValue':'5'}},'riskTiers':[{'isLowestRisk':1,'maintenanceMargin':'0.0033','maxLeverage':'150'}]}
        with tempfile.TemporaryDirectory() as td, patch.object(engine,'load',return_value=(a,a[:,:5],{},'fake',rules)), patch.object(engine,'PERIODS',(('continuous','2024-01-01','2024-01-03'),)),contextlib.redirect_stdout(io.StringIO()):
            out=Path(td)/'report.json';engine.run(Path('unused'),out);d=json.loads(out.read_text())
            self.assertEqual(len(d['periods']['continuous']),144)
            self.assertTrue(all(len(r['dailyEquity'])==2 for r in d['periods']['continuous']))
            self.assertEqual(d['input_sha256'],'fake')
    def test_rule_profiles(self):
        r={'instrument':{'lotSizeFilter':{'qtyStep':'0.001','minOrderQty':'0.001','minNotionalValue':'5'}},'riskTiers':[{'isLowestRisk':1,'maintenanceMargin':'0.0033','maxLeverage':'150'}]}
        x=rule_costs(r);self.assertEqual(x['frozen']['base'].min_notional,100);self.assertEqual(x['snapshot']['base'].min_notional,5);self.assertEqual(x['snapshot']['base'].mm,.0033)

if __name__=='__main__':unittest.main()
