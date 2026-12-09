import unittest
from paper_worker_decision import normalize_book, decide, fee_estimate
from paper_replay_coordinator import WORKERS
from decimal import Decimal

class DecisionTests(unittest.TestCase):
    def setUp(self):
        self.report=dict(ticker="FIXTURE",execution_enabled=False,recent_update=True,exchange_update_ms=100000,received_ms=100100,levels={"yes":[["0.4","20"]],"no":[["0.5","30"]]})
        self.quote=normalize_book(self.report,50,200,100.2)
        self.signal=dict(worker=WORKERS[0],source="paper_experiment",action="buy",side="yes",ticker="FIXTURE",id="one",issued_at=99,expires_at=102)
        self.account=dict(cash="250",positions=[])
    def test_book(self):
        self.assertEqual(self.quote["quotes"]["yes"]["ask"],"0.5")
        self.assertEqual(self.quote["quotes"]["no"]["ask_size"],"20")
    def test_buy(self):
        r=decide(WORKERS[0],self.signal,self.quote,self.account,100.2)
        self.assertEqual(r["action"],"buy")
        self.assertLessEqual(Decimal(r["qty"])*Decimal(".5")+Decimal(r["fee"]),5)
    def test_wait(self):
        self.assertEqual(decide(WORKERS[0],None,self.quote,self.account,100.2)["action"],"wait")
    def test_wrong_worker(self):
        self.assertEqual(decide(WORKERS[1],self.signal,self.quote,self.account,100.2)["action"],"wait")
    def test_stale(self):
        with self.assertRaises(ValueError): normalize_book(self.report,50,200,103)
    def test_crossed(self):
        self.report["levels"]["yes"]=[["0.6","20"]]
        with self.assertRaises(ValueError): normalize_book(self.report,50,200,100.2)
    def test_sell_no_position(self):
        self.signal["action"]="sell"
        self.assertEqual(decide(WORKERS[0],self.signal,self.quote,self.account,100.2)["action"],"wait")
    def test_sell_held(self):
        self.signal["action"]="sell"
        self.account["positions"]=[dict(ticker="FIXTURE",side="yes",qty="3")]
        self.assertEqual(decide(WORKERS[0],self.signal,self.quote,self.account,100.2)["qty"],"3.00")
    def test_fee(self):
        self.assertEqual(fee_estimate(1,".5",".07"),Decimal(".02"))
