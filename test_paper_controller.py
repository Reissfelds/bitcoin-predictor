import unittest
from paper_controller import PaperController
from paper_replay_coordinator import WORKERS

def event(worker=WORKERS[0], action="buy", ident="a", now=1020, price=".40", **overrides):
    intent=dict(worker=worker,id=ident,action=action,ticker="FIXTURE",side="yes",qty="10",fee=".10",issued_at=now-1,expires_at=now+1)
    intent.update(overrides)
    return dict(intent=intent,observed_at=now,quote=dict(ticker="FIXTURE",exchange_timestamp_verified=True,exchange_ts=now-.5,received_at=now-.25,opens=1000,closes=1900,quotes={"yes":dict(bid=price,ask=price,bid_size=100,ask_size=100)}))

class ControllerTests(unittest.TestCase):
    def setUp(self):
        self.c=PaperController(":memory:","fixture",1000)
        self.addCleanup(self.c.close)
    def test_five_accounts(self):
        events=[e for w in WORKERS for e in (event(w),event(w,"sell","b",1022,".60"))]
        r=self.c.replay(events)
        self.assertEqual(len(r["outcomes"]),10)
        self.assertTrue(all(x["status"]=="filled" for x in r["outcomes"]))
        self.assertTrue(all(float(a["net_pnl"])==1.8 and a["fills"]==2 for a in r["accounts"].values()))
    def test_wait(self):
        r=self.c.process(dict(intent=dict(worker=WORKERS[0],action="wait")))
        self.assertEqual(r["status"],"wait")
        self.assertEqual(self.c.bridge.report()[WORKERS[0]]["fills"],0)
    def test_duplicate(self):
        e=event()
        self.assertEqual(self.c.process(e)["status"],"filled")
        self.assertEqual(self.c.process(e)["status"],"duplicate")
        self.assertEqual(self.c.bridge.report()[WORKERS[0]]["fills"],1)
    def test_rejections(self):
        stale=event();stale["observed_at"]=1025
        unverified=event();unverified["quote"]["exchange_timestamp_verified"]=False
        mismatch=event();mismatch["quote"]["ticker"]="OTHER"
        r=self.c.replay([stale,unverified,mismatch,event(qty="101"),event(action="sell"),event(worker="unknown"),event(fee="-1")])
        self.assertTrue(all(x["status"]=="rejected" for x in r["outcomes"]))
        self.assertTrue(all(a["fills"]==0 for a in r["accounts"].values()))
    def test_isolation(self):
        self.c.process(event())
        report=self.c.bridge.report()
        self.assertEqual(report[WORKERS[0]]["cash"],"245.90")
        self.assertTrue(all(report[w]["cash"]=="250" for w in WORKERS[1:]))
    def test_open_position_not_profit(self):
        self.c.process(event())
        self.assertIsNone(self.c.bridge.report()[WORKERS[0]]["net_pnl"])

    def test_malformed_instruction(self):
        r=self.c.replay([{"intent":None},{"intent":[]},{"intent":"invalid"},event()])
        self.assertEqual([x["status"] for x in r["outcomes"]],["rejected"]*3+["filled"])
