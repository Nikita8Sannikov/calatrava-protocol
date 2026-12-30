"""v1.0 research: spot long + equal-quantity isolated perpetual short (1x)."""
from __future__ import annotations
import argparse, json, math, hashlib
from decimal import Decimal
from pathlib import Path
from dataclasses import asdict
from collections import deque
from download_bybit_history import atomic, BASE
from download_multi_history import START,END,SYMBOLS,dataset_path
from download_neutral_spot import ROOT
from multi_asset_engine import load_asset
from futures_backtest import BAR,DAY,PERIODS,ms
from futures_historical import validate_bars,SURCHARGE
LOCK=Path(__file__).with_name('selection-lock-v0.9.json')
from carver_engine import units

POLICIES=('always','positive7d','positive30d','carry5pct30d'); FRACTIONS=(.75,.90); CAPITALS=(50.,500.)
def common_step(a,b):
    a,b=Decimal(str(a)),Decimal(str(b));scale=10**max(0,-a.as_tuple().exponent,-b.as_tuple().exponent)
    x,y=int(a*scale),int(b*scale)
    if x<=0 or y<=0:raise ValueError('Invalid quantity grid')
    return float(Decimal(math.lcm(x,y))/scale)
def load_spot(path,symbol):
    raw=path.read_bytes();d=json.loads(raw)
    if (d['version'],d['source'],d['category'],d['symbol'],d['start'],d['endExclusive'])!=(1,BASE,'spot',symbol,START,END):raise ValueError('Spot provenance mismatch')
    r=d['rules'];lot=r['lotSizeFilter'];step=float(lot['basePrecision']);amt=float(lot['minOrderAmt']);minimum=float(lot.get('minOrderQty') or 0)
    if r['symbol']!=symbol or r['quoteCoin']!='USDT' or not all(math.isfinite(x) for x in (step,amt,minimum)) or step<=0 or amt<=0 or minimum<0:raise ValueError('Invalid spot rules')
    return validate_bars(d['trade'],START,END,7),(step,amt,minimum),hashlib.sha256(raw).hexdigest()
def signals(fund,start,end):
    # Strictly previous settled rates, including missing intervals as time rather than count.
    events=sorted(fund.items());idx=0;q7=deque();q30=deque();s7=s30=0.;out={}
    for t in range(start,end,DAY):
        while idx<len(events) and events[idx][0]<t:
            k,v=events[idx];q7.append((k,v));q30.append((k,v));s7+=v;s30+=v;idx+=1
        while q7 and q7[0][0]<t-7*DAY:s7-=q7.popleft()[1]
        while q30 and q30[0][0]<t-30*DAY:s30-=q30.popleft()[1]
        out[t]=dict(always=True,positive7d=s7>0,positive30d=s30>0,carry5pct30d=s30*365/30>.05)
    return out

class Carry:
    def __init__(self,initial,cost,spot_rules,case,fraction):
        self.initial=self.cash=self.peak=initial;self.dd=0.;self.c=cost;self.step=common_step(cost.qty_step,spot_rules[0]);self.min_amt=spot_rules[1];self.min_qty=spot_rules[2];self.sf=.001 if case=='base' else .002;self.surcharge=SURCHARGE if case=='stress' else 0.;self.fraction=fraction
        self.q=self.margin=self.entry=self.funding=self.fees=self.slippage=0.;self.opens=self.closes=self.liquidations=self.skips=0;self.locked=False
    def net(self,s,p):
        return self.cash+self.q*s*(1-self.c.slip)*(1-self.sf)+max(0.,self.margin+self.q*(self.entry-p*(1+self.c.slip)) - self.q*p*(1+self.c.slip)*self.c.fee)
    def mark(self,s,p):
        e=self.net(s,p);self.peak=max(self.peak,e);self.dd=max(self.dd,1-e/self.peak)
    def open(self,s,p):
        assert not self.q
        sb=s*(1+self.c.slip);ps=p*(1-self.c.slip);unit=sb*(1+self.sf)+ps*(1+self.c.fee)+p*(1+self.c.slip)*self.c.fee
        q=units(self.cash*self.fraction/unit,self.step)*self.step
        if q<=0 or q+1e-12<self.min_qty or q*sb<self.min_amt or q*ps<self.c.min_notional:self.skips+=1;return False
        self.q=q;self.margin=q*ps;self.entry=ps;fee=q*(sb*self.sf+ps*self.c.fee);self.cash-=q*sb+self.margin+fee;self.fees+=fee;self.slippage+=q*(sb-s+p-ps);self.opens+=1;return True
    def fund(self,mark,rate):
        amount=self.q*mark*(rate-self.surcharge);self.funding+=amount
        if amount>=0:self.cash+=amount
        else:
            paid=min(self.cash,-amount);self.cash-=paid;self.margin+=amount+paid
    def close(self,s,p,liquidated=False):
        if not self.q:return
        q=self.q;sb=s*(1-self.c.slip);pb=p*(1+self.c.slip);self.cash+=q*sb*(1-self.sf);self.fees+=q*sb*self.sf;self.slippage+=q*(s-sb)
        if liquidated:self.liquidations+=1;self.locked=True
        else:
            self.cash+=max(0.,self.margin+q*(self.entry-pb)-q*pb*self.c.fee);self.fees+=q*pb*self.c.fee;self.slippage+=q*(pb-p);self.closes+=1
        self.q=self.margin=self.entry=0.
    def liq(self,s,mark):
        if self.q and self.margin+self.q*(self.entry-mark)<=self.q*mark*(self.c.mm+self.c.fee):self.close(s,mark,True);return True
        return False

def simulate(spot,trade,mark,fund,states,lo,hi,policy,fraction,capital,cost,spot_rules,case):
    a=Carry(capital,cost,spot_rules,case,fraction);daily=[];first=int(trade[0,0]);i,j=(lo-first)//BAR,(hi-first)//BAR;held=0
    for k in range(i,j):
        t=int(trade[k,0]);so,sh,sl,sc=map(float,spot[k,1:5]);po,ph,pl,pc=map(float,trade[k,1:5]);mo,mh=map(float,mark[k,1:3]);a.liq(so,mo)
        if a.q and t in fund:a.fund(mo,fund[t]);a.liq(so,mo)
        a.mark(so,po)
        if t%DAY==0 and not a.locked:
            want=states[t][policy]
            if a.q and not want:a.close(so,po)
            if want and not a.q:a.open(so,po)
        if a.q:
            held+=1
            # Opposing extrema are a pessimistic bound, not an observed simultaneous quote.
            a.liq(sl,mh);a.mark(sl,ph)
        a.mark(sc,pc)
        if (t+BAR)%DAY==0:daily.append([t+BAR,a.net(sc,pc)])
    so,po,mo=float(spot[j,1]),float(trade[j,1]),float(mark[j,1]);a.liq(so,mo);a.mark(so,po);final=a.net(so,po);daily[-1][1]=final
    return dict(finalUSDT=final,returnPct=100*(final/capital-1),maxDrawdownPct=100*a.dd,opens=a.opens,closes=a.closes,liquidations=a.liquidations,skipped=a.skips,fundingNetReceived=a.funding,feesPaid=a.fees,slippageUSDT=a.slippage,heldBars=held,endQuantity=a.q,dailyEquity=daily)

def run(root=ROOT,out=Path('backtests/futures-neutral-v10.json'),expected=None):
    if expected is None:expected=json.loads(LOCK.read_text())['inputHashes']
    results={};hashes={};summary=[]
    for symbol in SYMBOLS:
        trade,mark,fund,h,_,_,costs=load_asset(dataset_path(symbol),symbol);spot,rules,sh=load_spot(root/symbol/'spot.json',symbol);hashes[symbol]={'perpetual':h,'spot':sh};
        if expected[symbol]!=h:raise ValueError(f'{symbol}: frozen v0.9 perpetual data mismatch')
        states=signals(fund,ms(PERIODS[0][1]),ms(PERIODS[-1][2]));results[symbol]={}
        for name,lo,hi in PERIODS:
            lo,hi=ms(lo),ms(hi);rr=[];i,j=(lo-START)//BAR,(hi-START)//BAR
            for cap in CAPITALS:
                for pol in POLICIES:
                    for f in FRACTIONS:
                        for case,cost in costs.items():rr.append(dict(initialUSDT=cap,policy=pol,fraction=f,case=case,**simulate(spot,trade,mark,fund,states,lo,hi,pol,f,cap,cost,rules,case)))
                group=[r for r in rr if r['initialUSDT']==cap];b={(r['policy'],r['fraction']):r for r in group if r['case']=='base'};s={(r['policy'],r['fraction']):r for r in group if r['case']=='stress'}
                passing=[k for k in b if all(r['opens']>0 and r['liquidations']==0 and r['finalUSDT']>cap for r in (b[k],s[k]))];print(symbol,name,cap,'active profitable both no liq',len(passing),flush=True)
                for k in sorted(passing,key=lambda k:min(b[k]['finalUSDT'],s[k]['finalUSDT']),reverse=True)[:3]:print(k,'base/stress',round(b[k]['finalUSDT'],2),round(s[k]['finalUSDT'],2),flush=True)
            results[symbol][name]=dict(spotPriceReturnPctNoCosts=100*(spot[j,1]/spot[i,1]-1),cashReturnPct=0.,runs=rr)
        for cap in CAPITALS:
            for pol in POLICIES:
                for f in FRACTIONS:
                    group=[r for p in results[symbol].values() for r in p['runs'] if (r['initialUSDT'],r['policy'],r['fraction'])==(cap,pol,f)];continuous=[r for r in results[symbol]['continuous']['runs'] if (r['initialUSDT'],r['policy'],r['fraction'])==(cap,pol,f)]
                    summary.append(dict(symbol=symbol,initialUSDT=cap,policy=pol,fraction=f,allPeriodsBoth=all(r['opens'] and not r['liquidations'] and r['finalUSDT']>cap for r in group),continuous=[{k:v for k,v in r.items() if k!='dailyEquity'} for r in continuous]))
    out.parent.mkdir(parents=True,exist_ok=True);meta=dict(version='futures-neutral-v10',inputHashes=hashes,totalRuns=sum(len(p['runs']) for s in results.values() for p in s.values()),historicalRulesVerified=False,approved=[],summary=summary);atomic(out,dict(**meta,periods=results));atomic(out.with_suffix('.summary.json'),meta);print('Saved',out,meta['totalRuns'])
if __name__=='__main__':
    p=argparse.ArgumentParser(description=__doc__);p.add_argument('--spot',type=Path,default=ROOT);p.add_argument('--out',type=Path,default=Path('backtests/futures-neutral-v10.json'));a=p.parse_args();run(a.spot,a.out)
