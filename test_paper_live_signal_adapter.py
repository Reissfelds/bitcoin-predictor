import unittest
from paper_live_signal_adapter import classify
from paper_replay_coordinator import WORKERS
class SignalTests(unittest.TestCase):
    def setUp(self):
        self.o=dict(event="ENTRY_EXIT_FORECAST",origin=100,horizon=4,ticker="KXBTC15M-FIXTURE",side="yes",signal="BUY_NOW_SHADOW")
    def test_entry(self):
        r=classify(WORKERS[0],self.o,101)
        self.assertEqual(r["status"],"explicit_shadow_entry_observed")
        self.assertFalse(r["execution_enabled"])
    def test_expired(self):
        self.assertEqual(classify(WORKERS[0],self.o,104)["status"],"expired_forecast")
    def test_wait(self):
        self.o["signal"]="WAIT"
        self.assertEqual(classify(WORKERS[0],self.o,101)["status"],"worker_wait")
    def test_forecasts(self):
        for w in WORKERS[1:4]:
            self.assertEqual(classify(w,{"event":"SHADOW_FORECAST"},101)["status"],"forecast_only_no_explicit_action")
    def test_flow(self):
        self.assertEqual(classify(WORKERS[4],{},101)["status"],"flow_only_no_explicit_action")
