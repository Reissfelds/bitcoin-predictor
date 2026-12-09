import tempfile
import unittest
from pathlib import Path
from paper_replay_coordinator import Replay, WORKERS

class ReplayTests(unittest.TestCase):
    def setUp(self):
        self.tmp=tempfile.TemporaryDirectory()
        self.path=str(Path(self.tmp.name)/"replay.sqlite")
        self.r=Replay(self.path,"test",1000)
        self.addCleanup(self.tmp.cleanup)
        self.addCleanup(lambda: self.r.close())
    def event(self, **kw):
        return dict(worker=WORKERS[0],type="synthetic_fill",fill=dict(ticker="synthetic",side="yes",action="buy",qty="10",price=".40",liquidity="100",fee=".10",now=1015,opens=1000,closes=1900,quote_time=1015)|kw)
    def test_balances(self):
        self.assertEqual(len(self.r.snapshot()),5)
        self.assertTrue(all(a["cash"]=="250" for a in self.r.snapshot().values()))
    def test_recovery(self):
        self.r.append("1",self.event())
        expected=self.r.snapshot()
        self.r.close()
        self.r=Replay(self.path,"test",1000)
        self.assertEqual(self.r.snapshot(),expected)
        self.assertEqual(expected[WORKERS[0]]["cash"],"245.90")
        self.assertEqual(expected[WORKERS[1]]["cash"],"250")
    def test_duplicate(self):
        self.assertTrue(self.r.append("1",self.event()))
        self.assertFalse(self.r.append("1",self.event()))
        self.assertEqual(len(self.r.snapshot()[WORKERS[0]]["journal"]),1)
    def test_conflict(self):
        self.r.append("1",self.event())
        with self.assertRaises(ValueError): self.r.append("1",self.event(qty="11"))
    def test_lockout(self):
        with self.assertRaises(ValueError): self.r.append("1",self.event(now=1014,quote_time=1014))
        self.assertEqual(self.r.snapshot()[WORKERS[0]]["cash"],"250")
    def test_roundtrip(self):
        self.r.append("1",self.event())
        self.r.append("2",self.event(action="sell",price=".60",now=1020,quote_time=1020))
        self.assertEqual(self.r.snapshot()[WORKERS[0]]["cash"],"251.80")
    def test_out_of_order(self):
        self.r.append("1",self.event(now=1020,quote_time=1020))
        with self.assertRaises(ValueError): self.r.append("2",self.event())
    def test_invalid_id(self):
        with self.assertRaises(ValueError): self.r.append("",self.event())
    def test_invalid_worker(self):
        with self.assertRaises(ValueError): self.r.append("1",self.event()|{"worker":"unknown"})
    def test_session_mismatch(self):
        with self.assertRaises(ValueError): Replay(self.path,"test",1001)
    def test_invalid_time(self):
        with self.assertRaises(ValueError): self.r.append("1",self.event(now=True))
    def test_invalid_start(self):
        with self.assertRaises(ValueError): Replay(self.path,"other",float("inf"))

    def test_performance_missing(self):
        self.assertTrue(all(a["net_pnl"] is None and a["status"] == "no_fill_evidence" for a in self.r.performance().values()))
    def test_performance_roundtrip(self):
        self.r.append("1",self.event())
        self.assertIsNone(self.r.performance()[WORKERS[0]]["net_pnl"])
        self.r.append("2",self.event(action="sell",price=".60",now=1020,quote_time=1020))
        result=self.r.performance()[WORKERS[0]]
        self.assertEqual(result["net_pnl"],"1.80")
        self.assertEqual(float(result["return_pct"]),.72)
        self.assertEqual(result["fills"],2)
        self.assertIsNone(self.r.performance()[WORKERS[1]]["net_pnl"])
