import json
from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch
import numpy as np
import pandas as pd
import optuna
import optimize_ema as m
import adaptive_backtest as adaptive
import catboost_backtest as ex
from catboost_regime import make_features
import robustness_backtest as robustness


def synthetic(start='2023-01-01',end='2024-02-01'):
    days=pd.date_range(start,end,inclusive='left',tz='UTC')
    n=len(days)*96
    t=np.arange(n+1)
    prices=50000*(1+.15*np.sin(t/(96*18))+.08*np.sin(t/(96*4))+.00006*t)
    closes=prices[1:].copy()
    daily=pd.Series(closes.reshape(-1,96)[:,-1],index=days)
    return m.Data(ex.ms(start),prices,np.r_[np.nan,closes],daily)

class OptimizeTest(unittest.TestCase):
    def test_baseline_parity_all_families_and_costs(self):
        d=synthetic(); start,end='2024-01-01','2024-02-01'
        daily=pd.DataFrame({'close':d.daily,'open':d.daily,'high':d.daily,'low':d.daily,'volume':1.})
        f=make_features(daily)
        rows=list(zip(range(d.start,d.start+len(d.opens)*ex.BAR,ex.BAR),d.opens.tolist()))
        names={'cross':'crossEMA50_200','band':'priceEMA50Band','volatility':'volatilityEMA50','adaptive':'adaptiveTwoSleeves','holdBTC':'holdBTC','holdUSDT':'holdUSDT'}
        for cost in m.SCENARIOS.values():
            with robustness.costs(cost):
                reference={r['name']:r for r in adaptive.simulate(rows,f,start,end)['results']}
                for family,name in names.items():
                    r=m.simulate(d,family,m.DEFAULT,start,end)
                    for key in ['finalUSDT','maxDrawdownUSDTpct','buys','sells','feesUSDT','avgBTCExposurePct']:
                        self.assertAlmostEqual(r[key],reference[name][key],places=8,msg=f'{family} {key}')
    def test_no_future_signal(self):
        d=synthetic(); days=pd.date_range('2024-01-01','2024-01-04',inclusive='left',tz='UTC')
        p=dict(m.DEFAULT)
        before=d.signals(days,'adaptive',p)
        daily=d.daily.copy(); daily.loc['2024-01-01':]*=3
        after=m.Data(d.start,d.opens,d.closes,daily).signals(days,'adaptive',p)
        for (a,b),(c,e) in zip(before[0],after[0]):
            self.assertEqual(a[0],c[0]); self.assertEqual(b[0],e[0])
        self.assertEqual(before[1][0],after[1][0]); self.assertNotEqual(before[0][1][0][1],after[0][1][0][1])
    def test_stop_locks_until_bear_then_bull(self):
        p={**m.DEFAULT,'exit':'stop','threshold':.05}; s=m.Sleeve(.0011,50000)
        self.assertFalse(s.step(45000,49000,False,1,0,0,p)) # open alone no signal
        self.assertTrue(s.step(45000,47000,False,1,0,0,p));self.assertTrue(s.locked)
        self.assertFalse(s.step(48000,48000,True,1,0,0,p))
        s.step(48000,48000,True,-1,0,0,p); self.assertFalse(s.locked)
        self.assertTrue(s.step(49000,48000,True,1,0,0,p))
    def test_take_and_trailing(self):
        for kind,closes in [('take',[52000,56000]),('trail',[60000,55000])]:
            p={**m.DEFAULT,'exit':kind,'threshold':.07};s=m.Sleeve(.0011,50000)
            self.assertFalse(s.step(closes[0],closes[0],False,1,0,0,p))
            self.assertTrue(s.step(closes[1],closes[1],False,1,0,0,p))
    def test_partial_and_cap(self):
        p={**m.DEFAULT,'sizing':'vol','cap':.8,'vol_target':.02};s=m.Sleeve(.0011,50000)
        self.assertTrue(s.step(50000,None,True,1,0,.04,p));a=s.a
        self.assertAlmostEqual(a.btc*50000/(a.cash+a.btc*50000),.5,places=4)
        self.assertTrue(s.step(50000,50000,True,-1,0,.04,p));self.assertLess(a.btc,1e-8)
    def test_score_prefers_growth_and_penalizes_drawdown(self):
        def r(value,dd): return {'base':{'2024':{'initialUSDT':50,'finalUSDT':value,'maxDrawdownUSDTpct':dd}}}
        self.assertGreater(m.score(r(75,20)),m.score(r(70,20)))
        self.assertGreater(m.score(r(75,20)),m.score(r(75,40)))
    def test_params_and_seed(self):
        for family in m.FAMILIES:
            for p in m.seed_params(family):
                q=m.params(family,optuna.trial.FixedTrial(p));self.assertEqual(q['fast'],50)
    def test_loader_terminal_only_and_gap(self):
        t=ex.ms('2023-01-01'); rows=[[t+i*ex.BAR,50000,51000,49000,50000,1] for i in range(97)]
        with tempfile.TemporaryDirectory() as tmp:
            p=Path(tmp)/'data.json'
            def write(r): p.write_text(json.dumps({'version':1,'candles':{'BTCUSDT':r}}))
            write(rows); d=m.load(p,'2023-01-02'); self.assertEqual(len(d.opens),97)
            rows[-1][4]=999999;write(rows);self.assertEqual(m.load(p,'2023-01-02').digest,d.digest)
            write(rows[:10]+rows[11:]);self.assertRaises(ValueError,m.load,p,'2023-01-02')
    def test_freeze_before_evaluation(self):
        d=synthetic(); calls=[]
        def load(_,end):
            calls.append(end)
            if end=='2026-12-24': self.assertTrue((out/'frozen.json').exists())
            return d
        def eval_(_d,f,p,periods):
            r={'initialUSDT':50,'finalUSDT':51,'returnUSDTpct':2,'maxDrawdownUSDTpct':1,'buys':1,'sells':1}
            return {s:{k:dict(r) for k,_,_ in periods} for s in m.SCENARIOS}
        with tempfile.TemporaryDirectory() as tmp:
            out=Path(tmp)/'out'
            with patch.object(m,'load',load),patch.object(m,'evaluate',eval_),patch.object(m,'DEV',(('dev','2024-01-01','2024-02-01'),)),patch.object(m,'EVAL',(('final','2024-01-01','2024-02-01'),)):
                r=m.run(Path('unused'),out,3,42)
            self.assertEqual(calls[:2],['2026-01-01','2026-12-24'])
            self.assertEqual(len((out/'trials.jsonl').read_text().splitlines()),12)
            self.assertFalse(r['global_untouched_holdout']); self.assertEqual(len(r['selected']),4)

if __name__=='__main__': unittest.main()
