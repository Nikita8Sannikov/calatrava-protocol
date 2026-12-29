import unittest, tempfile, contextlib, io, json
from pathlib import Path
from unittest.mock import patch
import numpy as np
import turtle_engine as eng
from turtle_engine import *
from futures_backtest import Costs

T=ms('2024-01-01'); C=Costs(fee=0,slip=0,min_notional=5,qty_step=.001)
L=Levels(1000,50000,40000,55000,35000,49000,41000)
def row(i,o,h,l,c,ml=None,mh=None,rate=None):return (T+i*BAR,o,h,l,c,o,mh if mh is not None else h,ml if ml is not None else l,c,rate)
def scenario(head,system='s1-unfiltered',mode='long-short',risk=.01,mx=4,initial=500,winner=False,terminal=None,cost=C,case='base'):
    p=head[-1][4]; rows=head+[row(i,p,p,p,p) for i in range(len(head),96)];return simulate(rows,terminal or (p,p),{T:L},{r[0]:winner for r in rows},system,mode,risk,mx,cost,case,initial)

class TurtleTests(unittest.TestCase):
    def test_levels_no_future(self):
        n=70; a=np.zeros((n*96,5));a[:,0]=T+np.arange(len(a))*BAR; p=np.repeat(np.arange(n)+100.,96);a[:,1]=p;a[:,2]=p+2;a[:,3]=p-2;a[:,4]=p
        d=daily_levels(a);t=T+60*DAY;self.assertEqual(d[t].high20,161);self.assertEqual(d[t].low20,138);self.assertAlmostEqual(d[t].n,4)
        a[60*96:,2]+=100;self.assertEqual(d[t],daily_levels(a)[t])
    def test_atr_native_float(self):
        n=56; a=np.zeros((n*96,5)); a[:,0]=T+np.arange(len(a))*BAR; a[:,1:5]=50000.; a[:,2]+=500.; a[:,3]-=500.
        self.assertIs(type(daily_levels(a)[T+55*DAY].n),float)
    def test_active_stop_numpy_json(self):
        lv=Levels(np.float64(1000),50000,40000,55000,35000,49000,41000)
        with patch(__name__+'.L',lv):
            result=scenario([row(0,49900,50200,49900,50100),row(1,50100,50200,47000,48000)])
        self.assertEqual(result['opens'],1); self.assertEqual(result['stopExits'],1)
        for key in ('lost25pct','lost50pct','lost90pct'): self.assertIs(type(result[key]),bool)
        self.assertEqual(json.loads(json.dumps(result,allow_nan=False)),result)
    def test_true_range_gap(self):
        n=56;a=np.zeros((n*96,5));a[:,0]=T+np.arange(len(a))*BAR;p=np.repeat(np.r_[np.full(20,100.),np.full(36,200.)],96);a[:,1:5]=p[:,None];a[:,2]+=1;a[:,3]-=1
        self.assertGreater(daily_levels(a)[T+55*DAY].n,2)
    def test_breakout_and_gap(self):
        self.assertEqual(breakout(49000,51000,48000,49000,L,20,False,'long-short'),(1,50000.1))
        self.assertEqual(breakout(52000,53000,51000,49000,L,20,False,'long-short'),(1,52000))
        self.assertIsNone(breakout(52000,53000,51000,52000,L,20,False,'long-short'))
    def test_ambiguity(self):self.assertIsNone(breakout(45000,51000,39000,45000,L,20,False,'long-short'))
    def test_size_floor(self):
        self.assertEqual(unit_qty(50,1000,.01,.001),0)
        self.assertAlmostEqual(unit_qty(500,1000,.01,.001),.005)
    def test_filtered_and_failsafe(self):
        self.assertEqual(scenario([row(0,49000,51000,49000,51000)],system='s1-filtered',winner=True)['opens'],0)
        self.assertEqual(scenario([row(0,54000,56000,54000,56000)],system='s1-filtered',winner=True)['opens'],1)
    def test_s2_and_short(self):
        self.assertEqual(scenario([row(0,49000,51000,49000,51000)],system='s2')['opens'],0)
        self.assertEqual(scenario([row(0,41000,41000,39000,39000)])['endPosition'],-1)
        self.assertEqual(scenario([row(0,41000,41000,39000,39000)],mode='long-flat')['opens'],0)
    def test_pyramid(self):
        head=[row(0,49900,50200,49900,50100),row(1,50100,50700,50100,50600),row(2,50600,51200,50600,51100),row(3,51100,51700,51100,51600)]
        a=scenario(head);b=scenario(head,mx=1);self.assertEqual(a['adds'],3);self.assertEqual(b['adds'],0);self.assertGreater(a['finalUSDT'],b['finalUSDT'])
    def test_stop_gap(self):
        a=scenario([row(0,49900,50200,49900,50100),row(1,47000,48000,47000,47000)]);self.assertEqual(a['stopExits'],1);self.assertEqual(a['endPosition'],0);self.assertAlmostEqual(a['finalUSDT'],484.9995)
    def test_channel_exit_precedes_stop(self):
        with patch(__name__+'.L',Levels(1000,50000,40000,55000,35000,49500,49000)):
            a=scenario([row(0,49900,50200,49900,50100),row(1,50100,50200,48500,49000)])
        self.assertEqual(a['channelExits'],1);self.assertEqual(a['stopExits'],0);self.assertEqual(a['endPosition'],0)
    def test_short_stop(self):
        a=scenario([row(0,41000,41000,39000,39000),row(1,43000,43000,42500,43000)])
        self.assertEqual(a['stopExits'],1);self.assertEqual(a['channelExits'],0);self.assertEqual(a['endPosition'],0)
    def test_entry_bar_stop(self):
        a=scenario([row(0,49000,51000,47000,50000)]);self.assertEqual(a['stopExits'],1);self.assertEqual(a['opens'],1);self.assertEqual(a['endPosition'],0)
    def test_mark_liquidation_priority(self):
        a=scenario([row(0,49900,50200,49900,50100),row(1,50100,50100,50000,50100,ml=30000)]);self.assertEqual(a['liquidations'],1)
    def test_small_capital(self):
        a=scenario([row(0,49900,50200,49900,50100)],initial=50);self.assertEqual(a['opens'],0);self.assertGreater(a['skippedUnits'],0);self.assertEqual(a['finalUSDT'],50)
    def test_funding(self):
        a=scenario([row(0,49900,50200,49900,50100,rate=.01),row(1,50100,50100,50100,50100,rate=.001)]);self.assertEqual(a['fundingEvents'],1);self.assertAlmostEqual(a['fundingNetPaid'],.2505)
    def test_shadow_no_future_and_winner(self):
        lv=Levels(1000,50000,40000,55000,35000,51000,50500)
        rs=[row(0,49900,50200,49900,50100),row(1,52000,53000,51900,52500),row(2,50600,50700,50400,50500),row(3,50500,50500,50500,50500)]
        d=shadow_winners(rs,{T:lv});self.assertFalse(d[T+2*BAR]);self.assertTrue(d[T+3*BAR]);self.assertEqual(shadow_winners(rs[:3],{T:lv}),{k:v for k,v in d.items() if k<T+3*BAR})
    def test_report_smoke(self):
        n=367;t=ms('2023-01-01'); x=np.arange(n);c=20000+30*x+1800*np.sin(x/14)+500*np.cos(x/4)
        a=np.zeros((n*96+1,7));a[:,0]=t+np.arange(len(a))*BAR;p=np.repeat(np.r_[c,c[-1]],96)[:len(a)];a[:,1:5]=p[:,None];a[:,2]+=5;a[:,3]-=5
        rules={'instrument':{'lotSizeFilter':{'qtyStep':'0.001','minOrderQty':'0.001','minNotionalValue':'5'}},'riskTiers':[{'isLowestRisk':1,'maintenanceMargin':'0.0033','maxLeverage':'150'}]}
        with tempfile.TemporaryDirectory() as td,patch.object(eng,'load',return_value=(a,a[:,:5],{},'fake',rules)),patch.object(eng,'PERIODS',(('continuous','2024-01-01','2024-01-03'),)),contextlib.redirect_stdout(io.StringIO()):
            out=Path(td)/'report.json';eng.run(Path('unused'),out);d=json.loads(out.read_text());self.assertEqual(len(d['periods']['continuous']),288);self.assertTrue(all(len(r['dailyEquity'])==2 for r in d['periods']['continuous']))
if __name__=='__main__':unittest.main()
