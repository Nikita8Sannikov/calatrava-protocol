import hashlib
import json
import tempfile
import unittest
from pathlib import Path
import pandas as pd
from catboost_backtest import (Account, FEE, SLIPPAGE, HALF_SPREAD, INITIAL_BTC, DAY, BAR,
                                NAMES, FOLDS, ms, target, simulate, predictions)


class FinancialTest(unittest.TestCase):
    def test_regime_mapping(self):
        self.assertTrue(target('catboost', {}, 'bull', False))
        self.assertFalse(target('catboost', {}, 'bear', True))
        self.assertFalse(target('catboost', {}, 'sideways', False))
        self.assertTrue(target('catboost', {}, 'sideways', True))
        with self.assertRaises(ValueError): target('catboost', {}, None, True)

    def test_ema_hysteresis(self):
        self.assertTrue(target('priceEMA50Band', {'close_ema50':.01}, None, True))
        self.assertFalse(target('priceEMA50Band', {'close_ema50':.01}, None, False))
        self.assertFalse(target('volatilityEMA50', {'close_ema50':-.04,'vol_20d':.03}, None, True))
        self.assertTrue(target('crossEMA50_200', {'ema50_200':.01}, None, False))

    def test_sale_and_buy(self):
        a=Account(peak=55.)
        self.assertTrue(a.execute(False,50000.))
        expected=INITIAL_BTC*50000*(1-HALF_SPREAD)*(1-SLIPPAGE)*(1-FEE)
        self.assertAlmostEqual(a.cash,expected)
        self.assertAlmostEqual(a.btc,0.)
        self.assertTrue(a.execute(True,45000.))
        self.assertGreater(a.btc,INITIAL_BTC)
        self.assertGreaterEqual(a.cash,0.)
        self.assertEqual((a.buys,a.sells),(1,1))

    def test_min_order(self):
        a=Account(btc=0., cash=.99, peak=.99)
        self.assertFalse(a.execute(True,50000.))
        self.assertEqual((a.cash,a.btc,a.skips),(.99,0.,1))

    def test_mark_and_terminal_no_trade(self):
        start,stop='2024-01-01','2024-01-03'
        lo,hi=ms(start),ms(stop)
        prices=[(t,50000. if t<lo+DAY else 40000.) for t in range(lo,hi+1,BAR)]
        idx=pd.to_datetime([lo,lo+DAY],unit='ms',utc=True)
        f=pd.DataFrame({'ema50_200':[.01,.01], 'close_ema50':[0.,0.], 'vol_20d':[.02,.02]},index=idx)
        result=simulate(prices,f,{lo:'bear',lo+DAY:'sideways',hi:'bull'},start,stop)
        a={r['name']:r for r in result['results']}
        self.assertEqual(set(a),set(NAMES))
        self.assertEqual(a['catboost']['buys'],0)
        self.assertEqual(a['catboost']['sells'],1)
        self.assertAlmostEqual(a['catboost']['finalUSDT'],a['holdUSDT']['finalUSDT'])
        self.assertAlmostEqual(a['holdBTC']['returnUSDTpct'],-20.)
        self.assertAlmostEqual(a['holdBTC']['maxDrawdownUSDTpct'],20.)
        with self.assertRaises(ValueError): simulate(prices[:-1],f,{lo:'bear'},start,stop)

    def test_prediction_provenance_and_labels_ignored(self):
        rows=[]; folds=[]
        for name,start,stop in FOLDS:
            folds.append({'name':name,'start':start,'end_exclusive':stop,'train':{'last_label_end':pd.to_datetime(ms(start)-DAY,unit='ms',utc=True).isoformat()}})
            for t in range(ms(start),ms(stop),DAY):
                rows.append({'fold':name,'at':pd.to_datetime(t,unit='ms',utc=True).isoformat(),'probabilities':{'bear':.5,'sideways':.3,'bull':.2},'predicted':'bear','label':'bull','forward_return':999})
        with tempfile.TemporaryDirectory() as d:
            p=Path(d)/'predictions.json'; p.write_text(json.dumps(rows))
            report=dict(version='catboost-regime-v1',final_period_evaluated=False,input_btc_dev_valid_sha256='digest',classes=['bear','sideways','bull'],horizon_days=7,threshold=.02,predictions_sha256=hashlib.sha256(p.read_bytes()).hexdigest(),folds=folds)
            self.assertEqual(set(predictions(p,report,'digest').values()),{'bear'})
            with self.assertRaises(ValueError): predictions(p,report,'wrong')
            p.write_text('[]')
            with self.assertRaises(ValueError): predictions(p,report,'digest')

if __name__=='__main__': unittest.main()
