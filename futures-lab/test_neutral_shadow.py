import json, tempfile, unittest
from pathlib import Path
from unittest.mock import patch
import numpy as np
from futures_backtest import BAR,DAY,Costs
from neutral_engine import Carry,common_step,signals,simulate,run
import neutral_engine as neutral
import shadow_arena as shadow
import download_neutral_spot as dl

class NewTests(unittest.TestCase):
    def test_grid_and_minimum(self):
        self.assertEqual(common_step(.003,.002),.006)
        a=Carry(50,Costs(qty_step=.001,min_notional=5),(.0001,5,0),'base',.9)
        self.assertFalse(a.open(80000,80000));self.assertEqual(a.cash,50)
    def test_equal_qty_accounting(self):
        a=Carry(50,Costs(qty_step=.1,min_notional=5,fee=0,slip=0),(.1,5,0),'base',.9);a.sf=0
        self.assertTrue(a.open(10,10));self.assertAlmostEqual(a.net(10,10),50);self.assertAlmostEqual(a.net(15,15),50)
        a.fund(10,.01);self.assertAlmostEqual(a.net(15,15),50+a.q*.1)
        e=a.net(15,15);a.close(15,15);self.assertAlmostEqual(a.cash,e)
    def test_basis_and_costs(self):
        a=Carry(50,Costs(qty_step=.1,min_notional=5),(.1,5,0),'base',.9);a.open(10,11)
        self.assertLess(a.net(10,11),50);self.assertGreater(a.net(10,10),a.net(10,11));e=a.net(10,10);a.close(10,10);self.assertAlmostEqual(e,a.cash)
    def test_liquidation_loses_hedge(self):
        a=Carry(50,Costs(qty_step=.1,min_notional=5),(.1,5,0),'stress',.9);a.open(10,10);self.assertTrue(a.liq(9,21));self.assertEqual(a.q,0);self.assertTrue(a.locked);self.assertEqual(a.liquidations,1)
    def test_no_future_funding(self):
        t=31*DAY;a={t-DAY:.001,t:-.5,t+DAY:.1};b={t-DAY:.001,t:.5,t+DAY:-.1}
        self.assertEqual(signals(a,t,t+DAY),signals(b,t,t+DAY));self.assertTrue(signals(a,t,t+DAY)[t]['positive7d'])
    def test_funding_after_entry_only(self):
        n=97;t=31*DAY;bars=np.array([[t+k*BAR,10,10,10,10,1,10] for k in range(n)],float);c=Costs(qty_step=.1,min_notional=5,fee=0,slip=0);fund={t:.2,t+BAR:.01}
        r=simulate(bars,bars,bars[:,:5],fund,{t:{'always':True}},t,t+DAY,'always',.9,50,c,(.1,5,0),'base');self.assertEqual(r['opens'],1);self.assertLess(r['fundingNetReceived'],1);self.assertGreater(r['fundingNetReceived'],0);self.assertEqual(len(r['dailyEquity']),1)
    def test_registration_future_and_no_reset(self):
        with tempfile.TemporaryDirectory() as td:
            p=Path(td)/'state.json';s=shadow.register(p,4*DAY+BAR,'abc',{});self.assertEqual(s['start'],5*DAY);self.assertFalse(s['approved']);self.assertFalse(s['realTrading']);
            with self.assertRaises(ValueError):shadow.register(p,5*DAY,'abc',{})
    def test_shadow_replay_no_prestart_positions(self):
        n=61*96+1;bars=np.array([[k*BAR,100,101,99,100,1,100] for k in range(n)],float);c=Costs(qty_step=.001,min_notional=5);r,bench=shadow.replay(bars,bars[:,:5],{},.1,{'base':c},60*DAY,61*DAY);self.assertEqual(bench['cash'],50);self.assertEqual(r['s1-filtered']['base']['opens'],0);self.assertEqual(r['s1-unfiltered']['base']['finalUSDT'],50);self.assertEqual(len(r['s1-filtered']['base']['dailyEquity']),1)
    def test_shadow_update_and_duplicate(self):
        oldend=59*DAY+BAR; interval=8*3600000
        def bars(lo,hi,mark=False):
            return [[t,100,101,99,100]+([] if mark else [1,100]) for t in range(lo,hi,BAR)]
        old=np.array(bars(0,oldend),float);oldmark=old[:,:5];fund={t:0. for t in range(0,oldend,interval)};cost=Costs(qty_step=.001,min_notional=5)
        with tempfile.TemporaryDirectory() as td:
            root=Path(td);hist=root/'history.json';hist.write_text('frozen');lock=root/'lock.json';lock.write_text(json.dumps({'status':'no_candidates_qualified','inputHashes':{'ETHUSDT':shadow.digest(hist)}}))
            def kl(cache,lo,hi,mark,get):return bars(lo,hi,mark)
            def fu(symbol,cache,lo,hi,get):return [[t,0.] for t in range(0,hi,interval) if t>=lo]
            with patch.object(shadow,'LOCK',lock),patch.object(shadow,'START',0),patch.object(shadow,'END',oldend),patch.object(shadow,'dataset_path',return_value=hist),patch.object(shadow,'load_asset',return_value=(old,oldmark,fund,'h',{},.1,{'base':cost,'stress':cost})),patch.object(shadow,'klines',side_effect=kl),patch.object(shadow,'funding_for',side_effect=fu):
                s=shadow.run(root/'out',59*DAY+2*BAR);self.assertEqual(s['start'],60*DAY)
                s=shadow.run(root/'out',61*DAY+2*BAR);self.assertEqual(len(s['observations']),1);self.assertEqual(s['lastObservedEnd'],61*DAY)
                s=shadow.run(root/'out',61*DAY+3*BAR);self.assertEqual(len(s['observations']),1)
                s=shadow.run(root/'out',62*DAY+2*BAR);self.assertEqual(len(s['observations']),2);self.assertEqual(s['latest']['s1-filtered']['base']['finalUSDT'],50)
                self.assertEqual(shadow.digest(root/'out'/s['extensionFile']),s['extensionHash'])
    def test_spot_category_and_cache(self):
        lo=0;hi=2*BAR;calls=[]
        def get(endpoint,**kw):
            calls.append(kw['category']);self.assertEqual(kw['symbol'],'ETHUSDT')
            if endpoint.endswith('instruments-info'):return {'list':[{'symbol':'ETHUSDT','quoteCoin':'USDT','status':'Trading'}]}
            return {'symbol':'ETHUSDT','category':'spot','list':[[str(t),'10','11','9','10','1','10'] for t in range(lo,hi,BAR)]}
        with tempfile.TemporaryDirectory() as td,patch.object(dl,'START',lo),patch.object(dl,'END',hi):
            p=dl.download('ETHUSDT',Path(td),get);self.assertEqual(json.loads(p.read_text())['category'],'spot');dl.download('ETHUSDT',Path(td),get);self.assertEqual(len(calls),3)
    def test_report_full_matrix_small(self):
        lo=neutral.START;hi=lo+DAY;bars=np.array([[lo+k*BAR,10,10,10,10,1,10] for k in range(97)],float);cost=Costs(qty_step=.1,min_notional=5)
        with tempfile.TemporaryDirectory() as td,patch.object(neutral,'PERIODS',(('continuous','2023-01-01','2023-01-02'),)),patch.object(neutral,'load_asset',return_value=(bars,bars[:,:5],{},'h',{},.1,{'base':cost,'stress':cost})),patch.object(neutral,'load_spot',return_value=(bars,(.1,5,0),'s')):
            out=Path(td)/'report.json';neutral.run(Path(td),out,expected={s:'h' for s in neutral.SYMBOLS});j=json.loads(out.read_text());self.assertEqual(j['totalRuns'],96);self.assertEqual(len(j['summary']),48);self.assertEqual(j['approved'],[])
if __name__=='__main__':unittest.main()
