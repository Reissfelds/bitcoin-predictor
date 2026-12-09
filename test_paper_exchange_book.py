import unittest
from paper_exchange_book import Book

def snapshot():
    return dict(type="orderbook_snapshot",sid=1,seq=1,sending_ts_ms=1000,msg=dict(market_ticker="FIXTURE",clock=1,yes_dollars_fp=[[".40","10"]],no_dollars_fp=[[".59","12"]]))

def delta(**kwargs):
    f=dict(type="orderbook_delta",sid=1,seq=2,sending_ts_ms=1100,msg=dict(market_ticker="FIXTURE",clock=2,ts_ms=1090,side="yes",price_dollars=".40",delta_fp="-2"))
    f.update(kwargs)
    return f

class BookTests(unittest.TestCase):
    def setUp(self):
        self.b=Book("FIXTURE")
        self.b.ingest(snapshot(),1001)
    def test_snapshot_not_timestamped(self):
        self.assertFalse(self.b.report(1001)["recent_update"])
    def test_delta(self):
        self.b.ingest(delta(),1101)
        r=self.b.report(1200)
        self.assertEqual(r["exchange_update_ms"],1090)
        self.assertEqual(r["update_age_ms"],110)
        self.assertEqual(r["levels"]["yes"],[["0.40","8"]])
        self.assertFalse(r["execution_enabled"])
    def test_stale(self):
        self.b.ingest(delta(),1101)
        self.assertFalse(self.b.report(4000)["recent_update"])
    def test_sequence_gap(self):
        with self.assertRaises(ValueError):
            self.b.ingest(delta(seq=3),1101)
        self.assertIsNone(self.b.report(1101)["levels"])
    def test_invalid_timestamp(self):
        f=delta()
        f["msg"]["ts_ms"]=1200
        with self.assertRaises(ValueError):
            self.b.ingest(f,1101)
    def test_negative_depth(self):
        f=delta()
        f["msg"]["delta_fp"]="-11"
        with self.assertRaises(ValueError):
            self.b.ingest(f,1101)
    def test_reset(self):
        self.b.reset()
        with self.assertRaises(ValueError):
            self.b.ingest(delta(),1101)
    def test_wrong_market(self):
        f=delta()
        f["msg"]["market_ticker"]="OTHER"
        with self.assertRaises(ValueError):
            self.b.ingest(f,1101)
