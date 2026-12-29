import copy, json, unittest
import numpy as np
import multi_statistical_selection as v


def fixture():
    hashes={s:str(i+1)*64 for i,s in enumerate(v.SYMBOLS)}
    single={s:dict(version=v.multi.VERSION,symbol=s,input_sha256=hashes[s],controls={},periods={}) for s in v.SYMBOLS}
    joint=dict(version=v.portfolio.VERSION,complete=True,inputHashes=hashes,controls={},periods={},totalRuns=0)
    cfg=next(v.multi.configurations());cfg2=next(v.portfolio.configurations())
    keys={('v07',('ETHUSDT',),'single',cap,cfg) for cap in v.CAPITALS}|{('v08',('ETHUSDT','SOLUSDT'),'equal',cap,cfg2) for cap in v.CAPITALS}
    for p,_,_ in v.PERIODS:
        t=v.dates_for(p); n=len(t);joint['controls'][p]=[dict(basket=list(b),priceHoldDailyMultiple=[[int(d),1.] for d in t]) for b in v.portfolio.BASKETS];joint['periods'][p]=[]
        for d in single.values():d['periods'][p]=[];d['controls'][p]={'perpetualPriceReturnPctNoCosts':0.}
        for k in sorted(keys):
            version,b,method,cap,c=k
            for case in v.CASES:
                # One profitable moving series, one flat control; no future data.
                e=cap*np.cumprod(np.where(np.arange(n)%2==0,1.002,.9995)) if version=='v07' else np.full(n,cap)
                r=dict(config=list(c),initialUSDT=cap,case=case,finalUSDT=float(e[-1]),returnPct=float(100*(e[-1]/cap-1)),maxDrawdownPct=2.,opens=10 if version=='v07' else 0,fills=20 if version=='v07' else 0,liquidations=0,dailyEquity=[[int(d),float(z)] for d,z in zip(t,e)])
                if version=='v07':single[b[0]]['periods'][p].append(r)
                else:joint['periods'][p].append(dict(r,basket=list(b),allocation=method));joint['totalRuns']+=1
    return single,joint,keys


class MultiStatTests(unittest.TestCase):
    def test_matrix(self):
        keys=v.expected_keys();self.assertEqual(len(keys),664);self.assertEqual(sum(k[0]=='v07' for k in keys),468);self.assertEqual(sum(k[0]=='v08' for k in keys),196)
    def test_collect_and_build(self):
        a,b,k=fixture();r=v.build(a,b,reps=50,expected=k);self.assertEqual(r['configs'],4);self.assertEqual(r['historicalRuns'],40);self.assertEqual(r['prospectiveApproved'],[]);self.assertEqual(len(r['groups']),2);self.assertTrue(all(x['nominalConfigs']==2 for x in r['groups']));self.assertTrue(all('primary' in x['screenFailures'] for x in r['candidates'] if x['config'][0]=='v08'));json.dumps(r,allow_nan=False)
    def test_missing_duplicate_and_wrong_hash(self):
        a,b,k=fixture();q=b['periods']['2025'];row=q.pop();
        with self.assertRaisesRegex(ValueError,'Incomplete'):v.collect(a,b,expected=k)
        q.extend([row,row]);
        with self.assertRaisesRegex(ValueError,'duplicate'):v.collect(a,b,expected=k)
        q.pop();a['ETHUSDT']['input_sha256']='a'*64
        with self.assertRaisesRegex(ValueError,'dataset mismatch'):v.collect(a,b,expected=k)
    def test_wrong_dates_and_benchmark(self):
        a,b,k=fixture();row=b['periods']['2025'][0];row['dailyEquity'][0][0]+=1
        with self.assertRaisesRegex(ValueError,'dates mismatch'):v.collect(a,b,expected=k)
        row['dailyEquity'][0][0]-=1;b['controls']['2025'][0]['priceHoldDailyMultiple'][-1][1]=2
        with self.assertRaisesRegex(ValueError,'benchmark mismatch'):v.collect(a,b,expected=k)
    def test_no_trade_or_liquidation_is_not_eligible(self):
        r=dict(opens=0,fills=20,liquidations=0,returnPct=5,maxDrawdownPct=10);self.assertFalse(v.primary(r));r['opens']=1;r['liquidations']=1;self.assertFalse(v.primary(r));r['liquidations']=0;self.assertTrue(v.primary(r))
    def test_duplicate_paths_and_no_approval(self):
        a,b,k=fixture();
        for p,_,_ in v.PERIODS:
            for r in b['periods'][p]:
                s=next(z for z in a['ETHUSDT']['periods'][p] if z['case']==r['case'] and z['initialUSDT']==r['initialUSDT']);r.update({f:copy.deepcopy(s[f]) for f in (*v.FIELDS,'dailyEquity')})
        out=v.build(a,b,reps=50,expected=k);self.assertEqual(len(out['duplicateContinuousPathGroups']),2);self.assertEqual(out['prospectiveApproved'],[])

if __name__=='__main__':unittest.main()
