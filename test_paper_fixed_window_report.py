import unittest
from paper_fixed_window_report import report
class FixedWindowTests(unittest.TestCase):
    def row(self, **kw):
        return dict(dict(event="ENTRY_EXIT_SCORE",observed_at=110,ticker="fixture",side="yes",origin=105,horizon=5,signal="BUY_NOW_SHADOW",simulated_pnl=-.2),**kw)
    def test_duplicate(self):
        r=report([self.row(),self.row()],100,120)
        self.assertEqual(r["buy_signals"],1)
        self.assertEqual(r["aggregate_hypothetical_pnl"],-.2)
        self.assertFalse(r["complete"])
    def test_conflict(self):
        r=report([self.row(),self.row(simulated_pnl=.1)],100,120,complete=True)
        self.assertEqual(r["conflicting"],1)
        self.assertEqual(r["buy_signals"],0)
        self.assertFalse(r["complete"])
    def test_window(self):
        r=report([self.row(observed_at=120),self.row(signal="WAIT")],100,120,complete=True)
        self.assertEqual(r["unique"],1)
        self.assertEqual(r["buy_signals"],0)
        self.assertTrue(r["complete"])
    def test_invalid(self):
        r=report([self.row(simulated_pnl=float("nan"))],100,120,complete=True)
        self.assertEqual(r["rejected"],1)
        self.assertFalse(r["complete"])
    def test_no_account_claim(self):
        r=report([self.row()],100,120)
        self.assertIsNone(r["account_return"])
        self.assertFalse(r["execution_enabled"])
