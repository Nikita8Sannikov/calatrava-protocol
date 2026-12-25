import unittest
from lab import *

class Tests(unittest.TestCase):
    def data(self,up=True):
        t=INTERVAL*100
        base={s:{t+i*BAR:(t+i*BAR,p,p*1.001,p*.999,p,100) for i in range(-32,97) for p in [((50000 if s=='BTC' else 100)*(1+(i+32)*.005) if i<0 else (50000 if s=='BTC' else 100)*(1.16+(i*.001 if up else -i*.001)))]} for s in SYMBOLS}
        return t,base
    def test_label(self):
        for up,expected in [(True,'APPROVE'),(False,'VETO')]:
            t,s=self.data(up);example,meta=opportunity(s,t,'BTC',t+97*BAR)
            self.assertEqual(meta['label'],expected);self.assertEqual(example['messages'][-1]['content'],expected)
            self.assertEqual(meta['net_pnl_usdt']>0,meta['incremental_sats']>0)
    def test_future_not_in_prompt(self):
        t,a=self.data(True);_,b=self.data(False)
        x,m=opportunity(a,t,'ETH',t+97*BAR); y,n=opportunity(b,t,'ETH',t+97*BAR)
        self.assertEqual(x['messages'][:-1],y['messages'][:-1]);self.assertNotEqual(m['label'],n['label'])
    def test_split_and_gaps(self):
        t,s=self.data();self.assertIsNone(opportunity(s,t,'BTC',t+96*BAR));del s['BTC'][t-2*BAR];self.assertIsNone(opportunity(s,t,'BTC',t+97*BAR))
    def test_flat_rsi(self):
        self.assertEqual(rsi([10]*32),50);self.assertEqual(rsi(list(range(1,33))),100)
    def test_invalid_response_is_no_trade(self):
        t,s=self.data();_,m=opportunity(s,t,'BTC',t+97*BAR);v=metric([m],['INVALID']);self.assertEqual(v['approved'],0);self.assertEqual(v['invalid'],1);self.assertEqual(v['incremental_sats_sum'],0)
    def test_costs(self):
        t,s=self.data();row=s['BTC'][t];s['BTC'][t+96*BAR]=(t+96*BAR,*row[1:]);_,m=opportunity(s,t,'BTC',t+97*BAR);self.assertLess(m['net_pnl_usdt'],0)

if __name__=='__main__': unittest.main()
