"""v1.1 controlled carry attribution and causal margin exit; no orders or approval."""
from __future__ import annotations
import argparse, hashlib, json, math
from pathlib import Path
from dataclasses import asdict
import neutral_engine as v10
from futures_backtest import BAR, DAY, PERIODS, ms
from download_bybit_history import atomic
from download_multi_history import SYMBOLS, dataset_path
from download_neutral_spot import ROOT

# These are sensitivity cases, not alternative admission criteria.
SCENARIOS = {
    'base': ('base', 0.),
    'high-cost-actual-funding': ('stress', 0.),
    'high-cost-funding-minus-0.5bp': ('stress', .00005),
    'high-cost-funding-minus-1bp': ('stress', .0001),
    'stress': ('stress', v10.SURCHARGE),
}
POLICIES = ('original', 'margin-exit')
HEADROOM = .25
OLD = Path('backtests/futures-neutral-v10.summary.json')
OUT = Path('backtests/futures-carry-sensitivity-v11.json')

class DiagnosticCarry(v10.Carry):
    def __init__(self, capital, cost, rules, case, fraction, surcharge):
        super().__init__(capital,cost,rules,case,fraction)
        self.surcharge=surcharge
        self.actual_funding=self.funding_penalty=0.
        self.margin_exits=0
        self.resume_at=0
    def fund(self, mark, rate):
        self.actual_funding += self.q*mark*rate
        self.funding_penalty += self.q*mark*self.surcharge
        super().fund(mark,rate)
    def protective_exit(self,t,s,p,mark):
        # Only the opening quote is observable at this decision. A gap through
        # liquidation is processed first; never pretend the stop saved it.
        if not self.q:return False
        headroom=(self.margin+self.q*(self.entry-mark))/(self.q*mark)-self.c.mm-self.c.fee
        if headroom>HEADROOM:return False
        self.close(s,p)
        self.margin_exits+=1
        # Skip the remainder of today AND the next full UTC day.
        self.resume_at=(t//DAY+2)*DAY
        return True

def simulate(spot,trade,mark,fund,states,lo,hi,policy,fraction,capital,cost,rules,case,surcharge,risk):
    if risk not in POLICIES:raise ValueError('Unknown risk policy')
    a=DiagnosticCarry(capital,cost,rules,case,fraction,surcharge)
    first=int(trade[0,0]);i,j=(lo-first)//BAR,(hi-first)//BAR
    if not 0<=i<j<len(trade) or lo%DAY or hi%DAY:raise ValueError('Invalid period')
    held=0;daily=[]
    for k in range(i,j):
        t=int(trade[k,0]);so,sh,sl,sc=map(float,spot[k,1:5]);po,ph,pl,pc=map(float,trade[k,1:5]);mo,mh=map(float,mark[k,1:3])
        a.liq(so,mo)
        if a.q and t in fund:a.fund(mo,fund[t]);a.liq(so,mo)
        a.mark(so,po)
        if risk=='margin-exit':a.protective_exit(t,so,po,mo)
        if t%DAY==0 and not a.locked and t>=a.resume_at:
            want=states[t][policy]
            if a.q and not want:a.close(so,po)
            if want and not a.q:a.open(so,po)
        if a.q:
            held+=1
            # Same pessimistic intrabar model as v1.0 for comparability.
            a.liq(sl,mh);a.mark(sl,ph)
        a.mark(sc,pc)
        if (t+BAR)%DAY==0:daily.append([t+BAR,a.net(sc,pc)])
    so,po,mo=float(spot[j,1]),float(trade[j,1]),float(mark[j,1]);a.liq(so,mo);a.mark(so,po);final=a.net(so,po);daily[-1][1]=final
    if not math.isclose(a.actual_funding-a.funding_penalty,a.funding,rel_tol=1e-9,abs_tol=1e-8):raise ValueError('Funding attribution mismatch')
    return dict(finalUSDT=final,returnPct=100*(final/capital-1),maxDrawdownPct=100*a.dd,opens=a.opens,closes=a.closes,liquidations=a.liquidations,skipped=a.skips,fundingNetReceived=a.funding,feesPaid=a.fees,slippageUSDT=a.slippage,heldBars=held,endQuantity=a.q,dailyEquity=daily,actualFundingReceived=a.actual_funding,stressFundingDebit=a.funding_penalty,marginExits=a.margin_exits)

KEYS=('finalUSDT','returnPct','maxDrawdownPct','opens','closes','liquidations','skipped','fundingNetReceived','feesPaid','slippageUSDT','heldBars','endQuantity')
def compare(old,new):
    for k in KEYS:
        if not math.isclose(old[k],new[k],rel_tol=1e-9,abs_tol=1e-8):raise ValueError(f'v1.0 parity failed: {k}: {old[k]} != {new[k]}')

def active_good(r):return bool(r['opens'] and r['liquidations']==0 and r['returnPct']>0)
def strip(r):return {k:v for k,v in r.items() if k!='dailyEquity'}
def summarize(rows):
    out=[]
    for symbol in SYMBOLS:
        for cap in v10.CAPITALS:
            for risk in POLICIES:
                for scenario in SCENARIOS:
                    group=[r for r in rows if r['symbol']==symbol and r['initialUSDT']==cap and r['riskPolicy']==risk and r['scenario']==scenario]
                    cont=[r for r in group if r['period']=='continuous']
                    good=[r for r in cont if active_good(r)]
                    all_periods=[r for r in good if all(active_good(x) for x in group if (x['policy'],x['fraction'])==(r['policy'],r['fraction']))]
                    out.append(dict(symbol=symbol,initialUSDT=cap,riskPolicy=risk,scenario=scenario,configs=len(cont),active=sum(r['opens']>0 for r in cont),liquidated=sum(r['liquidations']>0 for r in cont),profitableNoLiq=len(good),allPeriodsProfitableNoLiq=len(all_periods),top=[strip(x) for x in sorted(good,key=lambda r:r['finalUSDT'],reverse=True)[:3]]))
    return out

def run(old_path=OLD,root=ROOT,out=OUT,periods=PERIODS):
    raw=old_path.read_bytes();old=json.loads(raw)
    if old.get('version')!='futures-neutral-v10' or old.get('totalRuns')!=480 or len(old['summary'])!=48 or old.get('approved')!=[]:raise ValueError('Expected complete v1.0 summary without approval')
    hashes=old['inputHashes'];idx={}
    for r in old['summary']:
        for c in r['continuous']:
            key=(r['symbol'],r['initialUSDT'],r['policy'],r['fraction'],c['case'])
            if key in idx:raise ValueError('Duplicate old result')
            idx[key]=c
    if len(idx)!=96:raise ValueError('Missing v1.0 cases')
    rows=[];checked=0
    for symbol in SYMBOLS:
        trade,mark,fund,h,_,_,costs=v10.load_asset(dataset_path(symbol),symbol)
        spot,rules,sh=v10.load_spot(root/symbol/'spot.json',symbol)
        if hashes[symbol]!={'perpetual':h,'spot':sh}:raise ValueError('Frozen input hash mismatch: '+symbol)
        states=v10.signals(fund,min(ms(lo) for _,lo,_ in periods),max(ms(hi) for _,_,hi in periods))
        for name,lo,hi in periods:
            lo,hi=ms(lo),ms(hi)
            for cap in v10.CAPITALS:
                for pol in v10.POLICIES:
                    for f in v10.FRACTIONS:
                        for scenario,(case,surcharge) in SCENARIOS.items():
                            for risk in POLICIES:
                                r=simulate(spot,trade,mark,fund,states,lo,hi,pol,f,cap,costs[case],rules,case,surcharge,risk)
                                if name=='continuous' and risk=='original' and scenario in ('base','stress'):
                                    compare(idx[(symbol,cap,pol,f,scenario)],r);checked+=1
                                rows.append(dict(symbol=symbol,period=name,initialUSDT=cap,policy=pol,fraction=f,scenario=scenario,riskPolicy=risk,**r))
                print(symbol,name,cap,'complete',flush=True)
    if checked!=96:raise ValueError('Incomplete baseline parity check')
    meta=dict(version='futures-carry-sensitivity-v11',inputHashes=hashes,sourceSummarySha256=hashlib.sha256(raw).hexdigest(),totalRuns=len(rows),baselineReplayMatches=checked,scenarios=SCENARIOS,marginExitExcessHeadroom=HEADROOM,historicalRulesVerified=False,approved=[],summary=summarize(rows))
    out.parent.mkdir(parents=True,exist_ok=True);atomic(out,dict(**meta,runs=rows));atomic(out.with_suffix('.summary.json'),meta)
    print('Saved',out,len(rows),'baseline parity',checked)
    return meta
if __name__=='__main__':
    p=argparse.ArgumentParser(description=__doc__);p.add_argument('--old',type=Path,default=OLD);p.add_argument('--spot',type=Path,default=ROOT);p.add_argument('--out',type=Path,default=OUT);a=p.parse_args();run(a.old,a.spot,a.out)
