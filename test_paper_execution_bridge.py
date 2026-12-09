import tempfile
import unittest
from pathlib import Path
from paper_execution_bridge import ExecutionBridge
from paper_replay_coordinator import WORKERS

class BridgeTests(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.path = str(Path(tmp.name)/"paper.sqlite")
        self.b = ExecutionBridge(self.path, "synthetic", 1000)
        self.addCleanup(lambda: self.b.close())

    def intent(self, worker=WORKERS[0], **kw):
        return dict(worker=worker,id="buy",action="buy",side="yes",
                    ticker="fixture",issued_at=1015,expires_at=1030,
                    qty="10",fee=".10") | kw

    def quote(self, **kw):
        return dict(ticker="fixture",exchange_timestamp_verified=True,
                    exchange_ts=1016,received_at=1016,opens=1000,closes=1900,
                    quotes={"yes":{"bid":".39","ask":".40","bid_size":100,"ask_size":100}}) | kw

    def test_all_five_roundtrips(self):
        for w in WORKERS:
            self.assertTrue(self.b.execute(self.intent(w),self.quote(),1016))
            q=self.quote(exchange_ts=1020,received_at=1020,
                quotes={"yes":{"bid":".60","ask":".61","bid_size":100,"ask_size":100}})
            self.assertTrue(self.b.execute(self.intent(w,id="sell",action="sell",issued_at=1019),q,1020))
        for a in self.b.report().values():
            self.assertEqual(a["net_pnl"],"1.80")
            self.assertEqual(a["fills"],2)

    def test_duplicate(self):
        self.assertTrue(self.b.execute(self.intent(),self.quote(),1016))
        self.assertFalse(self.b.execute(self.intent(),self.quote(),1016))
        self.assertEqual(self.b.report()[WORKERS[0]]["fills"],1)

    def test_wait(self):
        self.assertFalse(self.b.execute(self.intent(action="wait"),{},1016))
        self.assertIsNone(self.b.report()[WORKERS[0]]["net_pnl"])

    def test_unverified(self):
        with self.assertRaises(ValueError):
            self.b.execute(self.intent(),self.quote(exchange_timestamp_verified=False),1016)

    def test_stale(self):
        with self.assertRaises(ValueError):
            self.b.execute(self.intent(),self.quote(),1020)

    def test_wrong_market(self):
        with self.assertRaises(ValueError):
            self.b.execute(self.intent(),self.quote(ticker="other"),1016)

    def test_no_short(self):
        with self.assertRaises(ValueError):
            self.b.execute(self.intent(action="sell"),self.quote(),1016)

    def test_restart(self):
        self.b.execute(self.intent(),self.quote(),1016)
        before=self.b.report()
        self.b.close()
        self.b=ExecutionBridge(self.path,"synthetic",1000)
        self.assertEqual(before,self.b.report())
