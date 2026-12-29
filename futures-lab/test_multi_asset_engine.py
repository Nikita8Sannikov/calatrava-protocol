import contextlib, io, json, tempfile, unittest
from pathlib import Path
from unittest.mock import patch
import numpy as np
import download_multi_history as d
import multi_asset_engine as m
from futures_backtest import BAR, DAY


def rules(symbol='ETHUSDT',step='0.01',tick='0.01'):
    return {'observedAt':'2026-12-29T00:00:00+00:00','historicalRulesVerified':False,
        'instrument':{'symbol':symbol,'contractType':'LinearPerpetual','settleCoin':'USDT','status':'Trading','launchTime':'0','priceFilter':{'tickSize':tick},'lotSizeFilter':{'qtyStep':step,'minOrderQty':step,'minNotionalValue':'5'}},
        'riskTiers':[{'symbol':symbol,'isLowestRisk':1,'maintenanceMargin':'0.005','maxLeverage':'50'}]}


def dataset(start,end,symbol='ETHUSDT'):
    trade=[[t,100,101,99,100,5,500] for t in range(start,end,BAR)]
    return dict(version=1,source=d.BASE,category='linear',symbol=symbol,start=start,endExclusive=end,intervalMs=BAR,trade=trade,mark=[r[:5] for r in trade],funding=[[t,0.0001] for t in range(start,end,32*BAR)],fundingGapsOver8h=[],rulesSnapshot=rules(symbol))


class MultiTests(unittest.TestCase):
    def test_paths_do_not_redownload_btc(self):
        self.assertEqual(d.dataset_path('BTCUSDT'),d.BTC)
        self.assertNotEqual(d.dataset_path('ETHUSDT'),d.dataset_path('SOLUSDT'))
        with self.assertRaises(ValueError):d.download('BTCUSDT')
    def test_download_and_cache_segregation(self):
        start=0;end=DAY+BAR; calls=[]
        def get(endpoint,**params):
            symbol=params['symbol'];calls.append((endpoint,symbol))
            q=rules(symbol)
            if endpoint.endswith('instruments-info'):return {'list':[q['instrument']]}
            if endpoint.endswith('risk-limit'):return {'list':q['riskTiers'],'nextPageCursor':''}
            if endpoint.endswith('funding/history'):
                return {'list':[{'symbol':symbol,'fundingRateTimestamp':str(t),'fundingRate':'0.0001'} for t in range(start,end,32*BAR) if t<=params['endTime']]}
            return {'symbol':symbol,'category':'linear','list':[[str(t),'100','101','99','100']+([] if 'mark-price' in endpoint else ['5','500']) for t in range(params['start'],params['end']+1,BAR)]}
        with tempfile.TemporaryDirectory() as tmp,contextlib.redirect_stdout(io.StringIO()):
            root=Path(tmp);p=d.download('ETHUSDT',root,start=start,end=end,get=get);q=d.download('SOLUSDT',root,start=start,end=end,get=get)
            self.assertEqual(json.loads(p.read_text())['symbol'],'ETHUSDT');self.assertEqual(json.loads(q.read_text())['symbol'],'SOLUSDT')
            self.assertEqual(len(json.loads(p.read_text())['trade']),97)
            self.assertNotEqual(p.parent/'pages',q.parent/'pages')
            calls.clear();d.download('ETHUSDT',root,start=start,end=end,get=get)
            self.assertEqual([x[0] for x in calls],['/v5/market/instruments-info','/v5/market/risk-limit'])
    def test_wrong_symbol_and_funding_gap_rejected(self):
        with tempfile.TemporaryDirectory() as tmp:
            root=Path(tmp)
            def get(endpoint,**params):return {'list':[{'symbol':'SOLUSDT','fundingRateTimestamp':'0','fundingRate':'0'}]}
            with self.assertRaises(ValueError):d.funding_for('ETHUSDT',root,0,DAY,get)
            def gap(endpoint,**params):return {'list':[{'symbol':'ETHUSDT','fundingRateTimestamp':'0','fundingRate':'0'}]}
            with self.assertRaises(ValueError):d.funding_for('ETHUSDT',root,0,DAY,gap)
    def test_strict_loader(self):
        with tempfile.TemporaryDirectory() as tmp,patch.object(m,'START',0),patch.object(m,'END',DAY+BAR):
            p=Path(tmp)/'a.json';a=dataset(0,DAY+BAR);p.write_text(json.dumps(a));t,mark,f,h,r,tick,c=m.load_asset(p,'ETHUSDT');self.assertEqual(len(t),97);self.assertEqual(tick,.01);self.assertEqual(c['base'].qty_step,.01)
            with self.assertRaises(ValueError):m.load_asset(p,'SOLUSDT')
            a['trade'].pop();p.write_text(json.dumps(a))
            with self.assertRaises(ValueError):m.load_asset(p,'ETHUSDT')
    def test_tick_restored_on_exception(self):
        old=m.turtle.TICK
        with self.assertRaises(RuntimeError):
            with m.turtle_tick(.001):
                self.assertEqual(m.turtle.TICK,.001);raise RuntimeError('test')
        self.assertEqual(m.turtle.TICK,old)
    def test_configs_unique(self):
        configs=list(m.configurations());self.assertEqual(len(configs),78);self.assertEqual(len(set(configs)),78)
    def test_synthetic_full_matrix_and_summary(self):
        n=367;start=m.START;x=np.arange(n);c=100+0.1*x+8*np.sin(x/14)+2*np.cos(x/4)
        a=np.zeros((n*96+1,7));a[:,0]=start+np.arange(len(a))*BAR
        a[:,1:5]=np.repeat(np.r_[c,c[-1]],96)[:len(a),None];a[:,2]+=0.2;a[:,3]-=0.2
        r=rules();cost=m.carver.rule_costs(r)['snapshot'];fixture=(a,a[:,:5],{},'fixture',r,.01,cost)
        with tempfile.TemporaryDirectory() as tmp,patch.object(m,'load_asset',return_value=fixture),contextlib.redirect_stdout(io.StringIO()):
            out=Path(tmp)/'a.json';report=m.run_asset('ETHUSDT',Path('unused'),out,periods=(('continuous','2024-01-01','2024-01-03'),));self.assertEqual(len(report['periods']['continuous']),312)
            self.assertTrue(all(len(x['dailyEquity'])==2 for x in report['periods']['continuous']));self.assertEqual(json.loads(out.read_text())['version'],m.VERSION)
            second={**report,'symbol':'SOLUSDT'};summary=m.summarize([report,second]);self.assertEqual(summary['totalRuns'],624);self.assertEqual(len(summary['matchedTransfers']),156);self.assertEqual(len(summary['metrics']),12);self.assertFalse(summary['statisticalScreenPerformed']);self.assertEqual(summary['prospectiveApproved'],[])
    def test_no_activity_not_profit(self):
        row={'opens':0,'liquidations':0,'returnPct':10,'maxDrawdownPct':0,'fills':20};self.assertFalse(m.good(row));row['opens']=1;self.assertTrue(m.primary(row));row['maxDrawdownPct']=31;self.assertFalse(m.primary(row))

if __name__=='__main__':unittest.main()
