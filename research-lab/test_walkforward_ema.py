import json
from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch
import walkforward_ema as w
import optimize_ema as m
from test_optimize_ema import synthetic


def row(ret, dd=10, trades=2):
    return dict(initialUSDT=50.,finalUSDT=50*(1+ret/100),returnUSDTpct=ret,
                maxDrawdownUSDTpct=dd,buys=trades,sells=0)


def result(name, ret, btc=0, cash=0, baseline=0):
    return {'fold':name,'results':{k:{s:{'test':row(v)} for s in m.SCENARIOS}
        for k,v in [('band-optimized',ret),('band-baseline',baseline),('holdBTC-baseline',btc),('holdUSDT-baseline',cash)]}}


class WalkForwardTest(unittest.TestCase):
    def test_expanding_periods_embargo(self):
        first=w.training_periods('2025-01-01'); last=w.training_periods('2026-07-01')
        self.assertEqual(first,(('2024-H1','2024-01-01','2024-07-01'),('2024-H2','2024-07-01','2024-12-31')))
        self.assertEqual(len(last),5)
        self.assertEqual(last[-1],('2026-H1','2026-01-01','2026-06-30'))
        self.assertEqual(first[0],last[0]); self.assertEqual(last[1][2],'2025-01-01')

    def test_invalid_fold_schedule(self):
        for folds in [(),(('x','2024-07-01','2025-01-01'),),
            (('a','2025-01-01','2025-07-01'),('b','2026-01-01','2026-07-01')),
            (('a','2025-01-01','2025-07-01'),('a','2025-07-01','2026-01-01'))]:
            with self.assertRaises(ValueError): w.validate_folds(folds)
        w.validate_folds(w.FOLDS)

    def test_comparison_strict_and_summary_reset_index(self):
        a=result('a',20,btc=10,cash=0,baseline=5)
        b=result('b',-10,btc=-20,cash=0,baseline=-5)
        c=w.summarize([a,b])['base']['band-optimized']
        self.assertAlmostEqual(c['reset_fold_growth_index_pct'],8.)
        self.assertEqual(c['positive_folds'],1); self.assertEqual(c['beats_both_and_positive_folds'],1)
        self.assertEqual(c['beats_own_baseline_folds'],1); self.assertEqual(c['trades'],4)
        self.assertEqual(c['worst_fold_return_pct'],-10); self.assertEqual(c['worst_individual_fold_dd_pct'],10)
        self.assertFalse(w.compare(result('x',10,btc=10),'base','band-optimized')['beats_both_and_positive'])

    def test_freezes_before_each_test_and_uses_only_train(self):
        folds=w.FOLDS[:2]; calls=[]; d=synthetic(end='2026-01-02')
        with tempfile.TemporaryDirectory() as td:
            out=Path(td)/'out'
            def load(_,end):
                calls.append(end)
                if end in [f[2] for f in folds]:
                    label=next(f[0] for f in folds if f[2]==end)
                    self.assertTrue((out/label/'frozen.json').exists())
                d.digest=end
                # distinct object, not mutable alias between load calls
                from copy import copy
                return copy(d)
            def evaluate(data,f,p,periods):
                for k,a,b in periods:
                    self.assertLessEqual(b,data.digest)
                    if k=='test': self.assertTrue(any((out/label/'frozen.json').exists() for label,x,y in folds if (x,y)==(a,b)))
                    else: self.assertNotEqual(data.digest,'2025-07-01')
                return {s:{k:row(2) for k,_,_ in periods} for s in m.SCENARIOS}
            with patch.object(m,'load',load),patch.object(m,'evaluate',evaluate):
                r=w.run(Path('unused'),out,3,42,folds)
            self.assertEqual(calls,['2024-12-31','2025-07-01','2024-12-31','2025-06-30','2025-07-01','2026-01-01','2025-06-30'])
            self.assertEqual(len(r['folds']),2); self.assertFalse(r['globally_untouched_holdout']); self.assertTrue(r['independent_fold_resets'])
            for f,_,_ in folds:
                records=[json.loads(l) for l in (out/f/'trials.jsonl').read_text().splitlines()]
                self.assertEqual(len(records),12); self.assertEqual({q['fold'] for q in records},{f})

    def test_reject_changed_training_prefix(self):
        d=synthetic(end='2025-07-02'); loads=[]
        with tempfile.TemporaryDirectory() as td:
            def load(_,end):
                from copy import copy
                loads.append(end); q=copy(d); q.digest=str(len(loads)); return q
            with patch.object(m,'load',load),patch.object(w,'select',return_value={}):
                with self.assertRaisesRegex(ValueError,'Training history changed'):
                    w.run(Path('unused'),Path(td)/'out',3,42,w.FOLDS[:1])
            self.assertEqual(loads,['2024-12-31','2025-07-01','2024-12-31'])

    def test_refuses_existing_output(self):
        with tempfile.TemporaryDirectory() as td:
            with self.assertRaises(FileExistsError): w.run(Path('unused'),Path(td),3)

if __name__=='__main__': unittest.main()
