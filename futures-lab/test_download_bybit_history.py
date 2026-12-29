import tempfile
import unittest
from pathlib import Path
from download_bybit_history import BAR, HOUR, SYMBOL, checked_rows, klines, funding, ms

class Tests(unittest.TestCase):
    def test_reverse_and_validation(self):
        r=[[str(t),'100','110','90','105','2','200'] for t in (BAR,0)]
        self.assertEqual([x[0] for x in checked_rows(r,0,2*BAR,False)],[0,BAR])
        for bad in [r[:1], [r[0],r[0]], [[0,100,80,90,105,2,200],r[0]]]:
            with self.assertRaises(ValueError): checked_rows(bad,0,2*BAR,False)
    def test_mark_shape(self):
        self.assertEqual(checked_rows([[0,1,2,.5,1]],0,BAR,True)[0][4],1)
    def test_pagination_cache(self):
        with tempfile.TemporaryDirectory() as d:
            calls=[]
            def get(endpoint,**kw):
                calls.append(kw)
                return {'list':[[t,1,2,.5,1] for t in reversed(range(kw['start'],kw['end']+1,BAR))]}
            self.assertEqual(len(klines(Path(d),0,1001*BAR,True,get)),1001)
            self.assertEqual(len(calls),2)
            self.assertEqual(len(klines(Path(d),0,1001*BAR,True,get)),1001)
            self.assertEqual(len(calls),2)
    def test_funding_backward(self):
        with tempfile.TemporaryDirectory() as d:
            events=[(i*8*HOUR,.0001*(-1)**i) for i in range(6)]
            def get(endpoint,**kw):
                return {'list':[{'symbol':SYMBOL,'fundingRateTimestamp':t,'fundingRate':r} for t,r in reversed([x for x in events if x[0]<=kw['endTime']][-2:])]}
            data,gaps=funding(Path(d),8*HOUR,48*HOUR,get)
            self.assertEqual(data,events[1:]); self.assertFalse(gaps)
    def test_funding_gap(self):
        with tempfile.TemporaryDirectory() as d:
            def get(endpoint,**kw):
                return {'list':[{'symbol':SYMBOL,'fundingRateTimestamp':t,'fundingRate':0} for t in (24*HOUR,0) if t<=kw['endTime']]}
            _,gaps=funding(Path(d),0,32*HOUR,get); self.assertEqual(gaps[0][2],24)
    def test_utc(self):
        self.assertEqual(ms('2024-01-01'),ms('2024-01-01T00:00:00Z'))

if __name__=='__main__': unittest.main()
