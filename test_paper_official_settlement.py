import unittest,json
from unittest.mock import patch,MagicMock
from paper_official_settlement import official_result,reconcile
from paper_replay_coordinator import Replay,WORKERS

class OfficialSettlementTests(unittest.TestCase):
    ticker="KXBTC15M-FIXTURE"
    def lookup(self,**changes):
        m=dict(ticker=self.ticker,status="finalized",result="yes")
        m.update(changes)
        response=MagicMock()
        response.__enter__.return_value.read.return_value=json.dumps({"market":m}).encode()
        with patch("paper_official_settlement.urlopen",return_value=response):
            return official_result(self.ticker)
    def test_finalized(self):
        self.assertEqual(self.lookup(),"yes")
    def test_pending(self):
        self.assertIsNone(self.lookup(status="closed"))
    def test_unknown_result(self):
        self.assertIsNone(self.lookup(result=""))
    def test_wrong_ticker(self):
        with self.assertRaises(ValueError): self.lookup(ticker="WRONG")
    def test_reconcile(self):
        r=Replay(":memory:","fixture",100)
        try:
            r.append("fill",dict(worker=WORKERS[0],type="synthetic_fill",fill=dict(ticker=self.ticker,side="yes",action="buy",qty="10",price=".4",liquidity="20",fee=".20",now=120,opens=100,closes=200,quote_time=119)))
            self.assertEqual(reconcile(r,lambda t:"yes",lambda:199),0)
            self.assertEqual(reconcile(r,lambda t:None,lambda:201),0)
            self.assertEqual(reconcile(r,lambda t:"yes",lambda:201),1)
            self.assertEqual(reconcile(r,lambda t:"yes",lambda:202),0)
            self.assertEqual(r.snapshot()[WORKERS[0]]["cash"],"255.80")
        finally: r.close()
