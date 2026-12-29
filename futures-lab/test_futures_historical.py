import unittest
from dataclasses import replace
from futures_backtest import Costs, BAR, DAY, FUND
from futures_historical import HistoricalAccount, simulate_historical, validate_bars, validate_funding, SURCHARGE

C=Costs(fee=0,slip=0,mm=.005,funding=0,min_notional=0,qty_step=.00001)
def row(t,o=100,lo=None,hi=None,mo=None,ml=None,mh=None,rate=None):
    mo=o if mo is None else mo
    return (t,o,hi if hi is not None else o,lo if lo is not None else o,o,mo,mh if mh is not None else mo,ml if ml is not None else mo,mo,rate)
class HistoricalTests(unittest.TestCase):
    def sim(self,rows,states=None,mode='long-flat',lev=10,fraction=1,case='base',terminal=(100,100)):
        return simulate_historical(rows,terminal,states or {0:1},mode,lev,fraction,case,cost=C)
    def test_mark_liquidates_even_trade_recovers(self):
        r=self.sim([row(0,ml=89)]); self.assertEqual(r['liquidations'],1); self.assertAlmostEqual(r['finalUSDT'],0)
    def test_trade_low_not_liquidation(self):
        r=self.sim([row(0,lo=89)]); self.assertEqual(r['liquidations'],0); self.assertAlmostEqual(r['finalUSDT'],50)
    def test_mark_short(self):
        r=self.sim([row(0,mh=110)],{0:-1},'long-short',20); self.assertEqual(r['liquidations'],1)
    def test_gap_precedes_exit(self):
        r=self.sim([row(0),row(DAY,mo=89)],{0:1,DAY:-1}); self.assertEqual(r['closes'],0); self.assertEqual(r['liquidations'],1)
    def test_funding_cash_first_then_margin(self):
        a=HistoricalAccount(2,.25,C); a.open(1,100); cash,margin=a.cash,a.margin
        a.historical_fund(100,.01); self.assertAlmostEqual(a.cash,cash-.25); self.assertEqual(a.margin,margin)
        a.historical_fund(100,2); self.assertEqual(a.cash,0); self.assertLess(a.margin,margin)
    def test_negative_rate_sign(self):
        for side,expected in ((1,51),(-1,49)):
            a=HistoricalAccount(2,1,C); a.open(side,100); a.historical_fund(100,-.01); self.assertAlmostEqual(a.net(100),expected)
    def test_exact_event_not_fixed_interval(self):
        r=self.sim([row(0,rate=.01),row(BAR,rate=.01),row(FUND)],lev=2)
        self.assertEqual(r['fundingEvents'],1); self.assertAlmostEqual(r['fundingNetPaid'],1)
    def test_mark_funding_not_trade_price(self):
        r=self.sim([row(0),row(BAR,mo=110,rate=.01)],lev=2); self.assertAlmostEqual(r['fundingNetPaid'],1.1)
    def test_stress_debit(self):
        r=self.sim([row(0),row(BAR,rate=0)],lev=2,case='stress'); self.assertAlmostEqual(r['fundingNetPaid'],100*SURCHARGE)
    def test_terminal_mark_liquidates(self):
        r=self.sim([row(0)],terminal=(100,89)); self.assertEqual(r['liquidations'],1)
    def test_lock_until_signal_change(self):
        r=self.sim([row(0,ml=89),row(DAY),row(2*DAY),row(3*DAY)],{0:1,DAY:1,2*DAY:-1,3*DAY:1},fraction=.25)
        self.assertEqual(r['opens'],2); self.assertEqual(r['liquidations'],1)
    def test_validate_funding(self):
        self.assertEqual(validate_funding([(0,.01),(FUND,-.01)],0,2*FUND),{0:.01,FUND:-.01})
        for bad in [[(0,0),(2*FUND,0)],[(0,0),(0,0)],[(1,0)],[]]:
            with self.assertRaises(ValueError): validate_funding(bad,0,3*FUND)
    def test_validate_bars(self):
        a=[[0,100,110,90,100],[BAR,100,110,90,100]]
        self.assertEqual(validate_bars(a,0,2*BAR,5).shape,(2,5))
        with self.assertRaises(ValueError): validate_bars([a[0],a[0]],0,2*BAR,5)
    def test_flat_cash_not_underwater(self):
        r=self.sim([row(0),row(DAY)],{0:-1,DAY:-1})
        self.assertEqual(r['observedTimeUnderPeakDays'],0)
    def test_full_report_smoke(self):
        import tempfile,json,contextlib,io
        from pathlib import Path
        from unittest.mock import patch
        import futures_historical as lab
        start=lab.ms('2023-01-01'); end=lab.ms('2024-01-03')+BAR
        trade=[]; mark=[]
        for t in range(start,end,BAR):
            p=50000+(t-start)/BAR*.1
            trade.append([t,p,p,p,p,1,50000]); mark.append([t,p,p,p,p])
        d={'version':1,'category':'linear','symbol':'BTCUSDT','intervalMs':BAR,'start':start,'endExclusive':end,
           'trade':trade,'mark':mark,'funding':[[t,.0001] for t in range(start,end,FUND)]}
        with tempfile.TemporaryDirectory() as tmp:
            src=Path(tmp)/'data.json'; out=Path(tmp)/'report.json'; src.write_text(json.dumps(d))
            with patch.object(lab,'PERIODS',(('smoke','2024-01-01','2024-01-03'),)),patch.object(lab,'LEV',(3,)),patch.object(lab,'FRACTIONS',(1.,)),contextlib.redirect_stdout(io.StringIO()):
                lab.run(src,out)
            report=json.loads(out.read_text()); self.assertEqual(report['version'],'futures-historical-v02')
            self.assertEqual(len(report['periods']['smoke']['results']['base']),10)
            self.assertIn('allPeriodsBothScenarios',report)
    def test_skip_reasons(self):
        a=HistoricalAccount(1,1,Costs()); self.assertFalse(a.open(1,50000)); self.assertEqual(a.skip_qty,1)
        a=HistoricalAccount(2,1,Costs()); self.assertFalse(a.open(1,50000)); self.assertEqual(a.skip_min_notional,1)

if __name__=='__main__': unittest.main()
