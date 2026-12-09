import unittest
from paper_worker_policies import proposed_action
from paper_replay_coordinator import WORKERS

class PolicyTests(unittest.TestCase):
    ticker="KXBTC15M-FIXTURE"
    def explicit(self,w):
        return dict(event="PAPER_EXPLICIT_ACTION",worker=w,ticker=self.ticker,side="yes",action="sell",id="fixture",issued_at=100,expires_at=102)
    def test_all_workers(self):
        for w in WORKERS:
            self.assertEqual(proposed_action(w,self.explicit(w),self.ticker,101)["action"],"sell")
    def test_entry(self):
        o=dict(event="ENTRY_EXIT_FORECAST",ticker=self.ticker,side="yes",signal="BUY_NOW_SHADOW",origin=100,horizon=3)
        self.assertEqual(proposed_action(WORKERS[0],o,self.ticker,101)["action"],"buy")
    def test_expired(self):
        w=WORKERS[0]
        self.assertEqual(proposed_action(w,self.explicit(w),self.ticker,102)["action"],"wait")
    def test_forecast_only(self):
        for w in WORKERS:
            self.assertEqual(proposed_action(w,{"event":"SHADOW_FORECAST"},self.ticker,101)["action"],"wait")
    def test_wrong_worker(self):
        self.assertEqual(proposed_action(WORKERS[1],self.explicit(WORKERS[0]),self.ticker,101)["action"],"wait")
    def test_wrong_market(self):
        w=WORKERS[0]
        self.assertEqual(proposed_action(w,self.explicit(w),"KXBTC15M-OTHER",101)["action"],"wait")
