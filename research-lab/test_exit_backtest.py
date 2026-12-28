import unittest
from unittest.mock import patch
import pandas as pd
import exit_backtest as ex
import adaptive_backtest as adaptive
import catboost_backtest as execution
import robustness_backtest as robustness

BULL={'ema50_200':.1,'close_ema50':.1,'vol_20d':.03}
BEAR={'ema50_200':-.1,'close_ema50':-.1,'vol_20d':.03}

class ExitTest(unittest.TestCase):
    def test_stop_uses_previous_close_not_open(self):
        s=ex.ExitStrategy('crossEMA50_200',50000,'stop5')
        s.step(None,45000,49000)
        self.assertEqual(s.risk_exits,0)
        s.step(None,43000,47000)
        self.assertEqual(s.risk_exits,1)
        self.assertAlmostEqual(s.accounts[0].cash,.0011*43000*(1-.0001)*(1-.0005)*(1-.001),places=8)
        self.assertTrue(s.locked)

    def test_take_and_reentry(self):
        s=ex.ExitStrategy('crossEMA50_200',50000,'take10')
        s.step(BULL,56000,56000)
        self.assertEqual(s.risk_exits,1)
        self.assertEqual(s.accounts[0].buys,0)
        s.step(BULL,53000,53000)
        self.assertEqual(s.accounts[0].buys,0)
        s.step(BEAR,49000,49000)
        self.assertFalse(s.locked)
        s.step(BULL,51000,51000)
        self.assertEqual(s.accounts[0].buys,1)
        self.assertEqual(s.entry,51000)

    def test_trailing_peak_only_closed_prices(self):
        s=ex.ExitStrategy('priceEMA50Band',50000,'trail7')
        s.step(None,70000,55000)
        self.assertEqual(s.high,55000)
        s.step(None,59000,60000)
        s.step(None,54000,56000)
        self.assertEqual(s.risk_exits,0)
        s.step(None,53000,55000)
        self.assertEqual(s.risk_exits,1)

    def test_failed_exit_retries_without_lookahead(self):
        s=ex.ExitStrategy('crossEMA50_200',50000,'stop5')
        with patch.object(execution,'MIN_ORDER',100):
            s.step(None,45000,45000)
        self.assertTrue(s.pending)
        self.assertEqual(s.risk_skips,1)
        self.assertEqual(s.risk_signals,1)
        s.step(None,50000,50000)
        self.assertEqual(s.risk_exits,1)
        self.assertFalse(s.pending)
        self.assertEqual(s.risk_signals,1)

    def test_normal_ema_exit_resets_reference(self):
        s=ex.ExitStrategy('crossEMA50_200',50000,'stop5')
        s.step(BEAR,49000,49000)
        self.assertIsNone(s.entry)
        self.assertEqual(s.risk_exits,0)
        s.step(BULL,47000,47000)
        self.assertEqual(s.entry,47000)

    def test_baseline_parity_and_no_terminal_trade(self):
        lo=execution.ms('2024-01-01'); hi=lo+2*execution.DAY
        rows=[(t,50000 if t<hi else 30000,50000 if t<hi else 30000) for t in range(lo,hi+1,execution.BAR)]
        # A pre-period close is deliberately not usable for an initial exit.
        rows[0]=(lo,50000,100)
        f=pd.DataFrame([BULL,BULL],index=pd.date_range('2024-01-01',periods=2,tz='UTC'))
        for costs in ex.SCENARIOS.values():
            with robustness.costs(costs):
                a=ex.simulate(rows,f,'2024-01-01','2024-01-03')
                b=adaptive.simulate([(t,p) for t,p,_ in rows],f,'2024-01-01','2024-01-03')
                actual={x['name']:x for x in a['results']}
                for control in b['results']:
                    self.assertEqual(actual[control['name']],control)
                self.assertEqual(len(actual),15)
                for n in ex.EMA:
                    for o in ex.OVERLAYS:
                        self.assertEqual(actual[n+'+'+o]['riskExits'],0)
                        self.assertEqual(actual[n+'+'+o]['buys']+actual[n+'+'+o]['sells'],0)

    def test_rejects_gap(self):
        with self.assertRaises(ValueError):
            ex.simulate([],None,'2024-01-01','2024-01-02')

if __name__=='__main__': unittest.main()
