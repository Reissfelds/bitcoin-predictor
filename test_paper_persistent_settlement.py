import unittest, tempfile, os
from decimal import Decimal
from paper_replay_coordinator import Replay, WORKERS

class SettlementTests(unittest.TestCase):
    def setUp(self):
        self.temp=tempfile.TemporaryDirectory()
        self.path=os.path.join(self.temp.name,"paper.sqlite")
        self.r=Replay(self.path,"fixture",100)
        self.w=WORKERS[0]
        self.r.append("fill",dict(worker=self.w,type="synthetic_fill",fill=dict(ticker="FIXTURE",side="yes",action="buy",qty="10",price=".4",liquidity="20",fee=".20",now=120,opens=100,closes=200,quote_time=119)))
    def tearDown(self):
        self.r.close()
        self.temp.cleanup()
    def settle(self,result="yes",now=201,ident="settlement"):
        return self.r.append(ident,dict(worker=self.w,type="settlement",ticker="FIXTURE",result=result,timestamp=now))
    def test_winner(self):
        self.assertTrue(self.settle())
        self.assertEqual(Decimal(self.r.snapshot()[self.w]["cash"]),Decimal("255.80"))
        self.assertEqual(self.r.performance()[self.w]["fills"],1)
    def test_loser(self):
        self.settle("no")
        self.assertEqual(Decimal(self.r.snapshot()[self.w]["cash"]),Decimal("245.80"))
    def test_duplicate(self):
        self.settle()
        self.assertFalse(self.settle())
        with self.assertRaises(ValueError): self.settle(ident="duplicate")
    def test_conflicting_outcome(self):
        self.settle()
        with self.assertRaises(ValueError): self.settle("no")
    def test_premature(self):
        with self.assertRaises(ValueError): self.settle(now=199)
    def test_restart(self):
        self.settle()
        before=self.r.snapshot()
        self.r.close()
        self.r=Replay(self.path,"fixture",100)
        self.assertEqual(self.r.snapshot(),before)
        self.assertFalse(self.settle())
    def test_isolation(self):
        self.settle()
        for worker in WORKERS[1:]:
            self.assertEqual(Decimal(self.r.snapshot()[worker]["cash"]),Decimal("250"))
