import json, tempfile, unittest
from pathlib import Path
import numpy as np
import optimize_quant as q


def rows(start='2023-12-30',end='2024-01-04'):
    t=np.arange(q.ms(start),q.ms(end),q.BAR); n=len(t); result=[]
    for base in (50000,2000,100):
        c=base*(1+.04*np.sin(np.arange(n)/9)+.00005*np.arange(n)); o=np.r_[c[0],c[:-1]]
        result.append(np.column_stack((t,o,np.maximum(o,c)*1.001,np.minimum(o,c)*.999,c,np.ones(n))))
    return result

def row(p=(50000,2000,100),c=None,m=(0,0,0),r=(50,50,50),e=(50000,2000,100),b=(0,0,0)):
    return (p,c or p,m,r,e,b)

class QuantTest(unittest.TestCase):
    def test_indicator_seed_and_rsi(self):
        a=np.array([np.arange(1,33),np.arange(32,0,-1),np.ones(32)],dtype=float)
        np.testing.assert_equal(q.rsi32(a),[100,0,50]); self.assertEqual(q.ema32(a,21)[2],1)
        v=1.; alpha=2/22
        for x in range(2,33): v=x*alpha+v*(1-alpha)
        self.assertEqual(q.ema32(a,21)[0],q.rounded(v))
    def test_previous_window_and_future_invariance(self):
        a=rows(); start=q.ms('2023-12-30'); d=q.Data(start,a,[50000,2000,100]); first=d.period('2024-01-01','2024-01-02',q.BASE)[0][0]; i=(q.ms('2024-01-01')+q.BAR-start)//q.BAR
        self.assertEqual(first[1][0],a[0][i-1,4]); self.assertAlmostEqual(first[5][0],100*(a[0][i-1,4]/max(a[0][i-13:i-1,2])-1))
        a[0][i:,4]*=1.4; d2=q.Data(start,a,[50000,2000,100]); self.assertEqual(first,d2.period('2024-01-01','2024-01-02',q.BASE)[0][0])
    def test_original_exit_before_entry_and_no_averaging(self):
        a=q.Account([50000,2000,100],q.COSTS['base']); a.step('meanReversion',q.BASE,row(r=(56,20,10),m=(0,-2,-3)),True); self.assertEqual((a.buys,a.sells),(0,1))
        a.step('meanReversion',q.BASE,row(r=(50,20,10),m=(0,-2,-3)),False); self.assertGreater(a.qty[2],0); self.assertEqual(a.buys,1); self.assertLessEqual(55-a.fees-a.cash,10.1)
        a.step('meanReversion',q.BASE,row(r=(50,50,10),m=(0,0,-3)),False); self.assertEqual(a.buys,1)
    def test_momentum_and_fraction(self):
        a=q.Account([50000,2000,100],q.COSTS['base']); p=dict(q.BASE,sizing='fraction',fraction=.5)
        a.step('momentum',p,row(e=(51000,2000,100)),True); cash=a.cash
        a.step('momentum',p,row(e=(49000,1900,99),b=(0,1,2)),False); self.assertGreater(a.qty[2],0); self.assertLessEqual(cash-a.cash,cash*.5+1e-8); self.assertAlmostEqual(cash-a.cash,cash*.5,places=4)
    def test_risk_closed_price_and_one_order(self):
        a=q.Account([50000,2000,100],q.COSTS['base']); p=dict(q.BASE,risk='stop',threshold=.05)
        a.step('meanReversion',p,row(p=(45000,2000,100),c=(50000,2000,100)),False); self.assertEqual(a.sells,0)
        a.step('meanReversion',p,row(p=(47000,2000,100),c=(47000,2000,100),r=(30,20,20),m=(-2,-2,-2)),False); self.assertEqual((a.risk_exits,a.sells,a.buys),(1,1,0))
    def test_take_and_trail(self):
        a=q.Account([50000,2000,100],q.COSTS['base']); p=dict(q.BASE,risk='take',threshold=.1)
        a.step('meanReversion',p,row(p=(56000,2000,100),c=(56000,2000,100)),True); self.assertEqual(a.sells,0)
        a.step('meanReversion',p,row(p=(54500,2000,100),c=(56000,2000,100)),False); self.assertEqual(a.risk_exits,1)
        b=q.Account([50000,2000,100],q.COSTS['base']); p=dict(q.BASE,risk='trail',threshold=.05)
        b.step('meanReversion',p,row(p=(55000,2000,100),c=(55000,2000,100)),False); self.assertEqual(b.sells,0)
        b.step('meanReversion',p,row(p=(52000,2000,100),c=(52000,2000,100)),False); self.assertEqual(b.risk_exits,1)
    def test_minimum_and_failed_screen_no_mutation(self):
        a=q.Account([50000,2000,100],q.COSTS['stress']); a.cash=4.; before=(a.cash,a.qty.copy(),a.fees)
        self.assertFalse(a.order(1,True,2000,10.,True)); self.assertEqual((a.cash,a.qty,a.fees),before)
        self.assertTrue(a.order(0,False,50000)); self.assertEqual((a.cash,a.qty,a.fees),before)
    def test_passive_terminal_and_cost(self):
        d=q.Data(q.ms('2023-12-30'),rows(),[50000,2000,100]); a=q.simulate(d,'holdBTC',q.BASE,'2024-01-01','2024-01-02',q.COSTS['base']); b=q.simulate(d,'holdUSDT',q.BASE,'2024-01-01','2024-01-02',q.COSTS['base']); self.assertEqual(a['sells'],0); self.assertEqual(b['sells'],1); self.assertAlmostEqual(b['returnPct'],-.159935005,places=5)
    def test_loader_and_gap_and_terminal_only(self):
        a=rows(); terminal=q.ms('2024-01-04'); raw={'version':1,'candles':{s:r.tolist()+[[terminal,100,0,0,0,0]] for s,r in zip(q.SYMBOLS,a)}}
        with tempfile.TemporaryDirectory() as tmp:
            p=Path(tmp)/'in.json'; p.write_text(json.dumps(raw)); d=q.load(p,'2024-01-04'); self.assertEqual(d.terminal,[100]*3)
            raw['candles']['ETHUSDT'].pop(100);p.write_text(json.dumps(raw));self.assertRaises(ValueError,q.load,p,'2024-01-04')
    def test_score(self):
        self.assertGreater(q.score([{'returnPct':10,'ddPct':5}]),q.score([{'returnPct':10,'ddPct':20}]))
        self.assertGreater(q.score([{'returnPct':10,'ddPct':5}]),q.score([{'returnPct':2,'ddPct':5}]))
    def test_real_optuna_smoke(self):
        a=rows(); terminal=q.ms('2024-01-04'); raw={'version':1,'candles':{s:r.tolist()+[[terminal,float(r[-1,4]),0,0,0,0]] for s,r in zip(q.SYMBOLS,a)}}
        with tempfile.TemporaryDirectory() as tmp:
            path=Path(tmp)/'in.json'; path.write_text(json.dumps(raw)); out=Path(tmp)/'out'; stages=(('small',(('train','2024-01-01','2024-01-02'),),(('test','2024-01-02','2024-01-04'),)),)
            result=q.run(path,out,3,stages=stages); self.assertEqual(len((out/'small/trials.jsonl').read_text().splitlines()),6); self.assertEqual(len(result['stages']['small']['results']['test']),6); self.assertTrue((out/'small/frozen.json').exists()); self.assertRaises(ValueError,q.run,path,out,3,42,stages)

if __name__=='__main__': unittest.main()
