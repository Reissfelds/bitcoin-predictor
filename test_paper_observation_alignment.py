import sqlite3, unittest
from paper_observation_alignment import align
from paper_replay_coordinator import WORKERS

class AlignmentTests(unittest.TestCase):
    def setUp(self):
        self.db=sqlite3.connect(":memory:")
        self.db.execute("CREATE TABLE market_book_history(ticker TEXT,sequence INTEGER,exchange_ms INTEGER,captured_ms INTEGER)")
        self.db.execute("INSERT INTO market_book_history VALUES ('KXBTC15M-A',1,119000,119500)")
    def tearDown(self):
        self.db.close()
    def test_all_five(self):
        rows=[dict(event="ENTRY_EXIT_FORECAST",origin=119,ticker="KXBTC15M-A"),dict(event="INDICATOR_DIRECTION_FORECAST",origin_ts=119),dict(event="FUSION_DIRECTION_FORECAST",origin_ts=119),dict(event="SHADOW_FORECAST",source_ts_ms=119000,ticker="KXBTC15M-A"),dict(timestamp=119)]
        for w,o in zip(WORKERS,rows):
            r=align(self.db,w,o,120)
            self.assertTrue(r["status"].startswith("aligned_"))
            self.assertFalse(r["execution_enabled"])
    def test_future_capture(self):
        self.db.execute("UPDATE market_book_history SET captured_ms=120001")
        self.assertEqual(align(self.db,WORKERS[4],dict(timestamp=119),120)["status"],"no_fresh_archived_quote")
    def test_wrong_contract(self):
        self.assertEqual(align(self.db,WORKERS[0],dict(event="ENTRY_EXIT_FORECAST",origin=119,ticker="KXBTC15M-B"),120)["status"],"no_fresh_archived_quote")
    def test_stale(self):
        self.assertEqual(align(self.db,WORKERS[4],dict(timestamp=119),122)["status"],"no_fresh_archived_quote")
    def test_invalid_origin(self):
        self.assertEqual(align(self.db,WORKERS[4],dict(timestamp=121),120)["status"],"future_origin")

    def test_clock_lead(self):
        r=align(self.db,WORKERS[0],dict(event="ENTRY_EXIT_FORECAST",origin=120.05),120)
        self.assertEqual(r["status"],"future_origin")
        self.assertEqual(r["clock_lead_ms"],50)
    def test_diagnostic(self):
        self.assertEqual(align(self.db,WORKERS[3],dict(event="TREND_INPUT_ERROR"),120)["status"],"diagnostic_only")

    def test_normalized_origin(self):
        o=dict(event="ENTRY_EXIT_FORECAST",origin=120.003,ticker="KXBTC15M-A",clock_probe=dict(offset_ns=-8000000,uncertainty_ns=2000000,age_ms=100))
        r=align(self.db,WORKERS[0],o,120)
        self.assertEqual(r["status"],"aligned_explicit_contract")
        self.assertEqual(r["original_origin"],120.003)
        self.assertAlmostEqual(r["normalized_origin"],119.995)
    def test_latency_spike(self):
        o=dict(event="ENTRY_EXIT_FORECAST",origin=119.9,clock_probe=dict(offset_ns=42589314,uncertainty_ns=53339508,age_ms=100))
        self.assertEqual(align(self.db,WORKERS[0],o,120)["status"],"clock_probe_rejected")
    def test_expired_probe(self):
        o=dict(event="ENTRY_EXIT_FORECAST",origin=119.9,clock_probe=dict(offset_ns=-8000000,uncertainty_ns=2000000,age_ms=16000))
        self.assertEqual(align(self.db,WORKERS[0],o,120)["status"],"clock_probe_rejected")
    def test_uncertain_order(self):
        o=dict(event="ENTRY_EXIT_FORECAST",origin=120.003,clock_probe=dict(offset_ns=-4000000,uncertainty_ns=3000000,age_ms=100))
        self.assertEqual(align(self.db,WORKERS[0],o,120)["status"],"clock_chronology_uncertain")

    def test_market_age_boundary(self):
        from paper_simulator_service import validate_book_age
        self.assertEqual(validate_book_age({"exchange_update_ms":1000},3000),2000)
        for data,now in [({"exchange_update_ms":1000},3001),({"exchange_update_ms":1001},1000),({"exchange_update_ms":True},1000),({},1000)]:
            with self.assertRaises(ValueError):
                validate_book_age(data,now)
