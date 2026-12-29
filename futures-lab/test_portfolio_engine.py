import unittest, tempfile, json, contextlib,io
from pathlib import Path
from unittest.mock import patch
import numpy as np
import portfolio_engine as p
from futures_backtest import BAR,DAY,Costs,ms
from turtle_engine import Levels


def fixture(days=2):
    start=ms('2024-01-01');first=start-365*DAY;idx=(start-first)//BAR
    out={}
    for s in p.SYMBOLS:
        c=Costs(min_notional=5,qty_step=.01);rows=[None]*idx
        for k in range(days*96+1):
            t=start+k*BAR;price=100+0.1*k
            rows.append((t,price,price+1,price-.5,price+.1,price,price+1,price-.5,price+.1,.0001 if k%32==0 else None))
        ts=range(start,start+days*DAY,DAY)
        out[s]=dict(first=first,rows=rows,states={t:(10.,10.,.4) for t in ts},cross={t:1 for t in ts},levels={t:Levels(1.,99.,80.,99.,80.,99.,80.) for t in ts},winners={start+k*BAR:False for k in range(days*96)},tick=.01,costs={'base':c,'stress':c},returns=np.sin(np.arange(365+days)/8)*.02,sha='fixture')
    return out,start,start+days*DAY

class PortfolioTests(unittest.TestCase):
    def test_cash_shared_not_duplicated(self):
        c=Costs(min_notional=5,qty_step=.01);w=p.Wallet({'A':c,'B':c},50,2)
        self.assertEqual(w.net({'A':100,'B':100}),50)
        self.assertTrue(w.add('A',1,.6,100));self.assertTrue(w.add('B',1,.6,100))
        self.assertLess(w.a['B'].qty,.6);self.assertGreaterEqual(w.cash,0);self.assertLess(w.net({'A':100,'B':100}),50)
        self.assertEqual(w.a['A'].cash+w.a['B'].cash,0)
    def test_isolated_liquidation_leaves_other_margin(self):
        c=Costs(min_notional=5,qty_step=.01);w=p.Wallet({'A':c,'B':c},50,5)
        w.add('A',1,.5,100);w.add('B',1,.5,100);cash=w.cash;margin=w.a['B'].margin
        self.assertTrue(w.a['A'].liquidation(75));self.assertEqual(w.cash,cash);self.assertEqual(w.a['B'].margin,margin)
    def test_funding_uses_common_cash(self):
        c=Costs(min_notional=5,qty_step=.01);w=p.Wallet({'A':c,'B':c},50,2);w.add('A',1,.2,100)
        cash=w.cash;w.call('A','historical_fund',100,.01);self.assertAlmostEqual(w.cash,cash-.2);self.assertEqual(w.a['A'].cash,0)
    def test_cash_reserve_no_same_bar_reuse(self):
        c=Costs(min_notional=5,qty_step=.01);w=p.Wallet({'A':c,'B':c},50,2)
        self.assertFalse(w.add('A',1,1,100,0));self.assertEqual(w.cash,50)
        self.assertTrue(w.add('A',1,1,100,10));self.assertGreaterEqual(w.cash,40)
    def test_correlation_and_inverse_vol(self):
        x=np.arange(1,36,dtype=float);a=np.column_stack([x,2*x]);w,s=p.allocations(a,'inverse-vol-corr')
        np.testing.assert_allclose(w,[2/3,1/3]);self.assertAlmostEqual(s,2**-.5)
        _,neg=p.allocations(np.column_stack([x,-x]),'inverse-vol-corr');self.assertEqual(neg,1)
    def test_closed_only_weight_invariance(self):
        m,lo,hi=fixture();b=p.SYMBOLS;before=p.plan_weights(m,b,'inverse-vol-corr',lo,lo+DAY)
        for s in b:m[s]['returns'][364:]=1000
        self.assertEqual(before,p.plan_weights(m,b,'inverse-vol-corr',lo,lo+DAY))
    def test_daily_and_turtle_active_and_json(self):
        m,lo,hi=fixture();b=('ETHUSDT','SOLUSDT');initial=50
        for cfg in [('daily','cross50_200','long-short','control'),('turtle','s1-filtered','long-short',.02,4)]:
            r=p.simulate(m,b,lo,hi,cfg,'equal','base',initial);self.assertGreater(r['opens'],0);self.assertGreaterEqual(r['minFreeCash'],0);self.assertEqual(len(r['dailyEquity']),2);self.assertAlmostEqual(r['dailyEquity'][-1][1],r['finalUSDT']);json.dumps(r,allow_nan=False)
            self.assertEqual(r['opens'],sum(x['opens'] for x in r['byAsset'].values()))
    def test_matrix_report_and_checkpoint(self):
        m,lo,hi=fixture();periods=(('continuous','2024-01-01','2024-01-03'),)
        self.assertEqual(len(list(p.configurations())),14)
        with tempfile.TemporaryDirectory() as tmp,patch.object(p,'prepare',return_value=m),contextlib.redirect_stdout(io.StringIO()):
            path=Path(tmp)/'report.json';r=p.run({},path,periods);self.assertEqual(r['totalRuns'],392);self.assertTrue(json.loads(path.read_text())['complete']);self.assertFalse(path.with_suffix('.partial.json').exists());self.assertEqual(r['prospectiveApproved'],[]);self.assertEqual(len(r['controls']['continuous']),5);summary=json.loads(path.with_suffix('.summary.json').read_text());self.assertEqual(len(summary['pairs']),196);self.assertEqual(len(summary['groups']),14)

if __name__=='__main__':unittest.main()
