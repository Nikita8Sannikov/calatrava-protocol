import unittest
import tempfile
from pathlib import Path
from dated_data_audit import deliveries, probe, run, BAR, START, DAY

S='ETHUSDT-29MAR24'
T=START+90*DAY
ROW={'symbol':S,'deliveryTime':str(T),'deliveryPrice':'3000'}

def get(endpoint,**kw):
    if endpoint.endswith('delivery-price'):
        return {'list':[ROW,{'symbol':'BTCUSDT','deliveryTime':str(T),'deliveryPrice':'1'}],'nextPageCursor':''}
    if endpoint.endswith('instruments-info'):
        return {'list':[{'symbol':S,'deliveryTime':str(T),'contractType':'LinearFutures','settleCoin':'USDT'}]}
    rows=[[str(t),'100','101','99','100']+([] if 'mark-price' in endpoint else ['1','100']) for t in range(kw['start'],kw['end']+1,BAR)]
    return {'list':rows[::-1]}

class DatedTests(unittest.TestCase):
    def test_filter_and_pagination(self):
        def pages(endpoint,**kw):
            self.assertEqual(kw['settleCoin'],'USDT')
            return {'list':[ROW] if kw.get('cursor') else [],'nextPageCursor':'' if kw.get('cursor') else 'next'}
        self.assertEqual(len(deliveries(pages)),1)
        self.assertEqual(len(deliveries(get)),1)
    def test_repeated_cursor(self):
        with self.assertRaises(ValueError): deliveries(lambda *a,**k:{'list':[],'nextPageCursor':'loop'})
    def test_complete(self):
        r=probe(deliveries(get)[0],get)
        self.assertTrue(r['probeComplete']); self.assertTrue(r['metadataAvailable']); self.assertEqual(r['tradeReturned'],672)
    def test_gap_and_metadata(self):
        def broken(endpoint,**kw):
            if endpoint.endswith('instruments-info'): return {'list':[]}
            r=get(endpoint,**kw)
            if 'mark-price' in endpoint: r['list'].pop()
            return r
        r=probe(deliveries(get)[0],broken)
        self.assertTrue(r['tradeComplete']); self.assertFalse(r['probeComplete']); self.assertFalse(r['metadataAvailable'])
    def test_report(self):
        with tempfile.TemporaryDirectory() as d:
            p=Path(d)/'report.json'; r=run(p,get)
            self.assertTrue(p.exists()); self.assertEqual(r['completeProbes'],1); self.assertEqual(r['approved'],[]); self.assertFalse(r['historicalRulesVerified'])

if __name__=='__main__': unittest.main()
