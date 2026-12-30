import copy, unittest
import pairs_audit as a
from futures_backtest import PERIODS,DAY,ms

class AuditTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        rows=[];summary=[]
        for pair,cap,n,e,g in sorted(a.matrix()):
            base=dict(pair=list(pair),initialUSDT=cap,window=n,entryZ=e,gross=g);cont=[]
            for p,lo,hi in PERIODS:
                for c in a.CASES:
                    r=dict(**base,period=p,case=c,finalUSDT=cap,returnPct=0.,opens=0,fills=0,liquidations=0,maxDrawdownPct=0.,dailyEquity=[[t,cap] for t in range(ms(lo)+DAY,ms(hi)+DAY,DAY)]);rows.append(r)
                    if p=='continuous':cont.append({k:v for k,v in r.items() if k!='dailyEquity'})
            summary.append(dict(**base,continuous=cont,allPeriodsBoth=False))
        cls.s=dict(version=a.pe.VERSION,inputHashes=a.EXPECTED,totalRuns=len(rows),summary=summary);cls.d=dict(**cls.s,runs=rows)
    def test_matrix_and_inactive(self):
        r=a.build(self.d,self.s,20);self.assertEqual(r['configs'],48);self.assertEqual(r['historicalRuns'],480);self.assertFalse(r['retrospectivePasses']);self.assertFalse(r['prospectiveApproved']);self.assertTrue(all('primary' in x['failures'] for x in r['candidates']))
    def test_missing_and_duplicate(self):
        for rows in (self.d['runs'][:-1],self.d['runs'][:-1]+self.d['runs'][:1]):
            with self.assertRaises(ValueError):a.build(dict(self.d,runs=rows),self.s,20)
    def test_wrong_dates(self):
        rows=self.d['runs'].copy();r=rows[0];rows[0]=dict(r,dailyEquity=[[t+DAY,v] for t,v in r['dailyEquity']]);
        with self.assertRaises(ValueError):a.build(dict(self.d,runs=rows),self.s,20)
    def test_mismatched_summary(self):
        with self.assertRaises(ValueError):a.build(self.d,dict(self.s,totalRuns=1),20)
    def test_different_paths_and_reset_gate(self):
        d=copy.deepcopy(self.d);s={k:v for k,v in d.items() if k!='runs'};target=a.key(s['summary'][0]);row=s['summary'][0]
        for r in d['runs']:
            if a.key(r)==target and r['period']=='continuous':
                gain=.10 if r['case']=='base' else .20;cap=r['initialUSDT'];n=len(r['dailyEquity']);r.update(opens=5 if r['case']=='base' else 6,fills=22,finalUSDT=cap*(1+gain),returnPct=100*gain)
                r['dailyEquity']=[[t,cap*(1+gain*(i+1)/n)] for i,(t,_) in enumerate(r['dailyEquity'])];row['continuous'][a.CASES.index(r['case'])]={k:v for k,v in r.items() if k!='dailyEquity'}
        r=a.build(d,s,20);x=next(x for x in r['candidates'] if x['config']==target);self.assertTrue(x['stressBetter']);self.assertTrue(x['differentOpenCounts']);self.assertIn('allPeriods',x['failures']);self.assertNotIn('primary',x['failures']);self.assertFalse(x['passesRetrospective']);self.assertEqual(len(x['cases']['base']['bootstrap']),3)
    def test_primary_requires_activity(self):
        self.assertFalse(a.primary(dict(opens=0,liquidations=0,returnPct=5,fills=30,maxDrawdownPct=5)))
if __name__=='__main__':unittest.main()
