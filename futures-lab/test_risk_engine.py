import unittest, tempfile, json, contextlib, io
from pathlib import Path
from unittest.mock import patch
import numpy as np
import risk_engine as r
from futures_backtest import Costs
from carver_engine import CAL_END

class RiskTests(unittest.TestCase):
    def test_cppi(self):
        self.assertAlmostEqual(r.risk_target(2,100,100,100,'cppi'),.6)
        self.assertAlmostEqual(r.risk_target(-2,100,100,100,'cppi'),-.6)
        self.assertEqual(r.risk_target(2,80,100,100,'cppi'),0)
    def test_drawdown(self):
        self.assertAlmostEqual(r.risk_target(1,90,100,100,'drawdown'),1)
        self.assertAlmostEqual(r.risk_target(1,82.5,100,100,'drawdown'),.5)
        self.assertEqual(r.risk_target(1,75,100,100,'drawdown'),0)
    def test_combined(self):
        self.assertAlmostEqual(r.risk_target(2,90,110,100,'combined'),(3*10/90)*(.25-(1-90/110))/.15)
    def test_control_and_invalid(self):
        self.assertEqual(r.risk_target(-3,100,100,100,'control'),-2)
        self.assertEqual(r.risk_target(1,0,100,100,'control'),0)
        with self.assertRaises(ValueError):r.risk_target(1,100,100,100,'wrong')
    def test_hybrid(self):
        self.assertEqual(r.target_signal('hybrid',(10.,10.,.5),-1,'long-short'),0)
        self.assertAlmostEqual(r.target_signal('hybrid',(10.,10.,.5),1,'long-short'),.8)
        self.assertEqual(r.target_signal('cross50_200',(10.,10.,.5),-1,'long-flat'),0)
    def test_no_buffer_reduction(self):
        a=r.RiskAccount(Costs(fee=0,slip=0,min_notional=5),5000)
        a.rebalance_risk(1,50000,False);a.rebalance_risk(.96,50000,False)
        self.assertAlmostEqual(a.qty,.096);self.assertEqual(a.reductions,1);self.assertAlmostEqual(a.net(50000),5000)
    def test_no_round_up(self):
        a=r.RiskAccount(Costs(fee=0,slip=0,min_notional=5),50)
        a.rebalance_risk(.6,50000,False);self.assertEqual(a.qty,0)
    def test_leverage(self):
        a=r.RiskAccount(Costs(fee=0,slip=0,min_notional=5),500)
        a.rebalance_risk(1,50000,False);self.assertAlmostEqual(a.margin,250);self.assertEqual(a.lev,2)
    def test_stats(self):
        self.assertIsNone(r.daily_stats([[1,100],[2,100]],100)['sharpe'])
        self.assertAlmostEqual(r.daily_stats([[1,90],[2,99]],100)['dailyES95Pct'],10)
    def test_simulation_gap_and_funding(self):
        t=CAL_END;rows=[(t+i*r.BAR,50000.,50000.,50000.,50000.,50000.,50000.,10000. if i==1 else 50000.,50000.,.001 if i==1 else None) for i in range(96)]
        d=r.simulate(rows,(50000.,50000.),{t:(10.,10.,.4)},{t:1},'cross50_200','long-flat','control',Costs(fee=0,slip=0,min_notional=5),'base',500)
        self.assertEqual(d['liquidations'],1);self.assertTrue(d['floorBreached']);self.assertGreater(d['fundingNetPaid'],0);json.dumps(d,allow_nan=False)
    def test_report(self):
        n=367;t=r.ms('2023-01-01');x=np.arange(n);c=20000+30*x+1800*np.sin(x/14)+500*np.cos(x/4)
        a=np.zeros((n*96+1,7));a[:,0]=t+np.arange(len(a))*r.BAR;a[:,1:5]=np.repeat(np.r_[c,c[-1]],96)[:len(a),None]
        rules={'instrument':{'lotSizeFilter':{'qtyStep':'0.001','minOrderQty':'0.001','minNotionalValue':'5'}},'riskTiers':[{'isLowestRisk':1,'maintenanceMargin':'0.0033','maxLeverage':'150'}]}
        with tempfile.TemporaryDirectory() as td,patch.object(r,'load',return_value=(a,a[:,:5],{},'fake',rules)),patch.object(r,'PERIODS',(('continuous','2024-01-01','2024-01-03'),)),contextlib.redirect_stdout(io.StringIO()):
            out=Path(td)/'r.json';r.run(Path('unused'),out);d=json.loads(out.read_text());self.assertEqual(len(d['periods']['continuous']),192);self.assertEqual(len(d['pairedComparisons']),24);self.assertTrue(all(len(x['dailyEquity'])==2 for x in d['periods']['continuous']))

if __name__=='__main__':unittest.main()
