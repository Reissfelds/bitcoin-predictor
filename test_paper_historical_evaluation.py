import unittest
from decimal import Decimal
from paper_historical_evaluation import evaluate
from paper_replay_coordinator import WORKERS

class HistoricalEvaluationTests(unittest.TestCase):
    def fill(self,worker=WORKERS[0]):
        return dict(source="recorded_replay",observed_at=120,intent=dict(worker=worker,id="buy1",action="buy",side="yes",ticker="KXBTC15M-FIXTURE",issued_at=118,expires_at=121,qty="10",fee=".20"),quote=dict(ticker="KXBTC15M-FIXTURE",exchange_timestamp_verified=True,exchange_ts=119,received_at=119.5,opens=100,closes=200,quotes={"yes":dict(bid=".39",ask=".40",bid_size="100",ask_size="100")}))
    def settlement(self,worker=WORKERS[0]):
        return dict(source="recorded_replay",type="settlement",observed_at=201,status="finalized",worker=worker,ticker="KXBTC15M-FIXTURE",result="yes")
    def run_rows(self,rows):
        return evaluate(rows,"replay-fixture",100)
    def test_five_workers(self):
        r=self.run_rows([self.fill(w) for w in WORKERS]+[self.settlement(w) for w in WORKERS])
        self.assertEqual([x["status"] for x in r["outcomes"]],["filled"]*5+["settled"]*5)
        self.assertTrue(all(Decimal(a["cash"])==Decimal("255.80") for a in r["accounts"].values()))
        self.assertFalse(r["execution_enabled"])
    def test_live_rejected(self):
        row=self.fill()
        row["source"]="live"
        self.assertEqual(self.run_rows([row])["outcomes"][0]["status"],"rejected")
    def test_unresolved(self):
        row=self.settlement()
        row["status"]="closed"
        self.assertEqual(self.run_rows([self.fill(),row])["outcomes"][1]["status"],"rejected")
    def test_duplicate(self):
        row=self.settlement()
        r=self.run_rows([self.fill(),row,row])
        self.assertEqual(r["outcomes"][-1]["status"],"duplicate")
        self.assertEqual(Decimal(r["accounts"][WORKERS[0]]["cash"]),Decimal("255.80"))
    def test_order(self):
        r=self.run_rows([self.settlement(),self.fill()])
        self.assertEqual(r["outcomes"][-1]["status"],"rejected")
    def test_session(self):
        with self.assertRaises(ValueError):
            evaluate([],"production",100)
