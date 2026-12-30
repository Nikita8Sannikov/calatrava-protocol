import unittest, json, tempfile
from pathlib import Path
from unittest.mock import patch
import numpy as np
from futures_backtest import BAR, DAY, Costs
import neutral_engine as v10
import carry_sensitivity as v11

class SensitivityTests(unittest.TestCase):
    def fixture(self,case='base'):
        t=31*DAY;bars=np.array([[t+k*BAR,10,10,10,10,1,10] for k in range(97)],float)
        c=Costs(qty_step=.1,min_notional=5,fee=.001,slip=.0005)
        return bars,bars.copy(),bars[:,:5].copy(),{t:.1,t+BAR:.001},{t:{'always':True}},t,t+DAY,'always',.9,50.,c,(.1,5,0),case
    def test_parity(self):
        for case,s in [('base',0.),('stress',v10.SURCHARGE)]:
            args=self.fixture(case);old=v10.simulate(*args);new=v11.simulate(*args,s,'original');v11.compare(old,new);self.assertEqual(old['dailyEquity'],new['dailyEquity'])
    def test_funding_attribution(self):
        args=self.fixture('stress');r=v11.simulate(*args,.0001,'original');self.assertGreater(r['actualFundingReceived'],0);self.assertGreater(r['stressFundingDebit'],0);self.assertAlmostEqual(r['actualFundingReceived']-r['stressFundingDebit'],r['fundingNetReceived'])
    def test_funding_sensitivity(self):
        args=self.fixture('stress');a=v11.simulate(*args,0.,'original');b=v11.simulate(*args,.0002,'original');self.assertGreater(a['finalUSDT'],b['finalUSDT']);self.assertEqual(a['opens'],b['opens'])
    def test_exit_before_liquidation(self):
        args=list(self.fixture());spot,trade,mark=args[:3]
        for x in (spot,trade,mark):x[1,1:5]=16.2;x[2:,1:5]=21.
        a=v11.simulate(*args,0.,'original');b=v11.simulate(*args,0.,'margin-exit');self.assertEqual(a['liquidations'],1);self.assertEqual(b['liquidations'],0);self.assertEqual(b['marginExits'],1);self.assertEqual(b['opens'],1);self.assertEqual(b['endQuantity'],0)
    def test_gap_cannot_be_saved(self):
        args=list(self.fixture());
        for x in args[:3]:x[1:,1:5]=21.
        r=v11.simulate(*args,0.,'margin-exit');self.assertEqual(r['liquidations'],1);self.assertEqual(r['marginExits'],0)
    def test_cooldown(self):
        a=v11.DiagnosticCarry(50,Costs(qty_step=.1,min_notional=5),(.1,5,0),'base',.9,0.);a.open(10,10);self.assertTrue(a.protective_exit(31*DAY+BAR,16,16,16));self.assertEqual(a.resume_at,33*DAY)
    def test_inactive_not_profit(self):
        self.assertFalse(v11.active_good(dict(opens=0,liquidations=0,returnPct=1)))
    def test_changed_baseline_rejected(self):
        r=v11.simulate(*self.fixture(),0.,'original');old=dict(r,finalUSDT=r['finalUSDT']+1)
        with self.assertRaises(ValueError):v11.compare(old,r)
    def test_full_report_smoke(self):
        from futures_backtest import ms
        t=ms('2024-01-01');bars=np.array([[t+k*BAR,10,10,10,10,1,10] for k in range(97)],float)
        cost=Costs(qty_step=.1,min_notional=5);rules=(.1,5,0);fund={t+BAR:.0001};states=v10.signals(fund,t,t+DAY)
        summary=[];hashes={s:{'perpetual':'p','spot':'s'} for s in v11.SYMBOLS}
        for symbol in v11.SYMBOLS:
            for cap in v10.CAPITALS:
                for pol in v10.POLICIES:
                    for f in v10.FRACTIONS:
                        summary.append(dict(symbol=symbol,initialUSDT=cap,policy=pol,fraction=f,continuous=[dict(case=case,**v10.simulate(bars,bars,bars[:,:5],fund,states,t,t+DAY,pol,f,cap,cost,rules,case)) for case in ('base','stress')]))
        with tempfile.TemporaryDirectory() as td:
            p=Path(td);old=p/'old.json';out=p/'new.json';old.write_text(json.dumps(dict(version='futures-neutral-v10',totalRuns=480,approved=[],summary=summary,inputHashes=hashes)))
            with patch.object(v10,'load_asset',return_value=(bars,bars[:,:5],fund,'p',{},.1,{'base':cost,'stress':cost})),patch.object(v10,'load_spot',return_value=(bars,rules,'s')):
                r=v11.run(old,p,out,periods=(('continuous','2024-01-01','2024-01-02'),));self.assertEqual(r['totalRuns'],480);self.assertEqual(r['baselineReplayMatches'],96);self.assertEqual(len(r['summary']),60);self.assertEqual(r['approved'],[]);self.assertEqual(len(json.loads(out.read_text())['runs']),480)
                bad=json.loads(old.read_text());bad['inputHashes']['BTCUSDT']['spot']='wrong';old.write_text(json.dumps(bad))
                with self.assertRaises(ValueError):v11.run(old,p,out,periods=(('continuous','2024-01-01','2024-01-02'),))
if __name__=='__main__':unittest.main()
