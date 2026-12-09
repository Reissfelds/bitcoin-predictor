import unittest
from paper_integrated_cycle import IntegratedCycle
from paper_execution_bridge import ExecutionBridge
from paper_replay_coordinator import WORKERS

class IntegratedCycleTests(unittest.TestCase):
    def setUp(self):
        self.b=ExecutionBridge(":memory:","fixture-integrated",100)
        self.c=IntegratedCycle(self.b)
    def tearDown(self):
        self.b.close()
    def book(self,t):
        return dict(ticker="KXBTC15M-FIXTURE",execution_enabled=False,recent_update=True,exchange_update_ms=t*1000,received_ms=t*1000,levels={"yes":[[".40","100"]],"no":[[".50","100"]]})
    def action(self,w,t,action="buy"):
        return dict(event="PAPER_EXPLICIT_ACTION",worker=w,ticker="KXBTC15M-FIXTURE",id=action,side="yes",action=action,issued_at=t-1,expires_at=t+2)
    def call(self,w,o,t,book=None):
        return self.c.process(w,o,book or self.book(t),100,200,t)
    def test_all_five_buy_sell(self):
        for w in WORKERS:
            self.assertEqual(self.call(w,self.action(w,120),120)["status"],"filled")
            self.assertEqual(self.call(w,self.action(w,130,"sell"),130)["status"],"filled")
        self.assertTrue(all(a["fills"]==2 and a["open_positions"]==0 for a in self.b.report().values()))
    def test_duplicate(self):
        w=WORKERS[0]
        o=self.action(w,120)
        self.assertEqual(self.call(w,o,120)["status"],"filled")
        self.assertEqual(self.call(w,o,121)["status"],"duplicate")
    def test_stale(self):
        w=WORKERS[0]
        self.assertEqual(self.call(w,self.action(w,125),125,self.book(120))["status"],"rejected")
    def test_missing_action(self):
        for w in WORKERS:
            self.assertEqual(self.call(w,{"event":"SHADOW_FORECAST","predictions":{"velocity":"UP"}},120)["status"],"wait")
    def test_window(self):
        w=WORKERS[0]
        self.assertEqual(self.call(w,self.action(w,400),400)["status"],"outside_window")
