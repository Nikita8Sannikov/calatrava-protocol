import unittest
from pathlib import Path
import tempfile
import json

import numpy as np
import pandas as pd

from catboost_regime import (make_features, select_rows, fit_model, predict,
                             metrics, sma_ema, read_daily, training_start, evaluate, FEATURES, CLASSES, DEV, VAL, END)


def synthetic():
    rng = np.random.default_rng(32)
    idx = pd.date_range(pd.Timestamp('2022-01-01',tz='UTC'), END-pd.Timedelta(days=1), freq='D', tz='UTC')
    o = 20000*np.exp(np.cumsum(rng.normal(0,.028,len(idx))))
    c = o*np.exp(rng.normal(0,.01,len(idx)))
    return pd.DataFrame(dict(open=o, high=np.maximum(o,c)*1.01, low=np.minimum(o,c)*.99,
                             close=c, volume=rng.uniform(10,100,len(idx))), index=idx)


class ResearchTest(unittest.TestCase):
    def test_ema_seed(self):
        self.assertTrue(np.isnan(sma_ema(pd.Series([1.,2.,3.,4.]),3).iloc[1]))
        np.testing.assert_allclose(sma_ema(pd.Series([1.,2.,3.,4.]),3).iloc[2:], [2,3])

    def test_features_ignore_same_day_and_future(self):
        d = synthetic(); t = VAL
        a = make_features(d)
        d.loc[t:, ['open','high','low','close','volume']] *= 5
        b = make_features(d)
        pd.testing.assert_frame_equal(a.loc[:t,list(FEATURES)], b.loc[:t,list(FEATURES)])

    def test_target_uses_decision_open_and_seven_day_open(self):
        d=synthetic(); t=VAL
        d.loc[t,'open']=100; d.loc[t+pd.Timedelta(days=7),'open']=103
        f=make_features(d)
        self.assertEqual(f.loc[t,'label'],'bull')
        self.assertAlmostEqual(f.loc[t,'forward_return'],.03)
        self.assertEqual(f.loc[t,'label_end'],t+pd.Timedelta(days=7))
        self.assertTrue(pd.isna(f.iloc[-1].label))

    def test_purge_train_boundary(self):
        f=make_features(synthetic())
        train=select_rows(f,DEV,VAL,labelled=True)
        self.assertLess(train.label_end.max(),VAL)
        self.assertEqual(train.index[-1],VAL-pd.Timedelta(days=8))
        self.assertEqual(len(select_rows(f,VAL,END,labelled=False)),181)

    def test_predictions_class_order_and_metrics(self):
        f=make_features(synthetic()); train=select_rows(f,DEV,VAL,labelled=True)
        model=fit_model(train); rows=select_rows(f,VAL,END,labelled=True)
        p=predict(model,rows)
        self.assertEqual(p.shape,(len(rows),3))
        np.testing.assert_allclose(p.sum(axis=1),1)
        self.assertEqual(metrics(rows.label,p)['rows'],len(rows))
        self.assertEqual(set(model.classes_),set(CLASSES))

    def test_read_excludes_final_and_rejects_gap(self):
        start=(END-pd.Timedelta(days=2)).value//1_000_000
        rows=[[int(start+i*900000),100,101,99,100,1] for i in range(193)]
        with tempfile.TemporaryDirectory() as tmp:
            p=Path(tmp)/'in.json'
            def write(): p.write_text(json.dumps(dict(version=1,candles={'BTCUSDT':rows})))
            write(); d,h=read_daily(p); self.assertEqual(len(d),2)
            rows[-1][4]=123456; write(); self.assertEqual(read_daily(p)[1],h)
            del rows[2]; write()
            with self.assertRaisesRegex(ValueError,'gaps'): read_daily(p)

    def test_short_warmup_does_not_remove_evaluation_days(self):
        d = synthetic().loc['2022-10-01':]
        f = make_features(d)
        start = training_start(d)
        self.assertEqual(start, pd.Timestamp('2023-04-19', tz='UTC'))
        self.assertTrue(f.loc[DEV, list(FEATURES)].isna().any())
        first_eval = pd.Timestamp('2024-01-01', tz='UTC')
        stop = pd.Timestamp('2025-01-01', tz='UTC')
        train = select_rows(f, start, first_eval, labelled=True)
        self.assertEqual(train.index[0], start)
        self.assertLess(train.label_end.max(), first_eval)
        _, report, pred = evaluate(f, first_eval, stop, 'development-2024', start)
        self.assertEqual(report['train']['first'], start.isoformat())
        self.assertEqual(len(pred), 366)
        self.assertEqual(report['catboost']['rows'], 359)

    def test_full_warmup_preserves_original_start(self):
        self.assertEqual(training_start(synthetic()), DEV)

    def test_invalid_feature_after_warmup_is_rejected(self):
        d = synthetic().loc['2022-10-01':]
        f = make_features(d)
        start = training_start(d)
        bad = start + pd.Timedelta(days=5)
        f.loc[bad, 'volume_ratio_20d'] = np.nan
        with self.assertRaisesRegex(ValueError, '2023-04-24.*volume_ratio_20d'):
            select_rows(f, start, VAL, labelled=True)

    def test_missing_class_rejected(self):
        f=make_features(synthetic()); train=select_rows(f,DEV,VAL,labelled=True).copy()
        train['label']='bear'
        with self.assertRaisesRegex(ValueError,'three classes'): fit_model(train)


if __name__ == '__main__': unittest.main()
