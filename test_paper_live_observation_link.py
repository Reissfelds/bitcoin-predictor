import unittest
from paper_live_observation_link import inspect
from paper_replay_coordinator import WORKERS

class LinkTests(unittest.TestCase):
    def test_all_workers(self):
        for w in WORKERS:
            r=inspect(w,{"event":"forecast"})
            self.assertEqual(r["status"],"observation_only")
            self.assertFalse(r["execution_enabled"])
    def test_book_provenance(self):
        q=dict(bid=.4,ask=.5,bid_size=10,ask_size=10)
        r=inspect(WORKERS[0],dict(event="ENTRY_EXIT_BOOK",ticker="FIXTURE",at=1020,source_ts=1019,remaining=100,request_ms=20,quotes={"yes":q,"no":q}))
        self.assertEqual(r["status"],"unverified_exchange_timestamp")
        self.assertFalse(r["quote_timestamp_verified"])
        self.assertFalse(r["execution_enabled"])
    def test_invalid_book(self):
        self.assertEqual(inspect(WORKERS[0],{"event":"ENTRY_EXIT_BOOK"})["status"],"invalid_book")
    def test_unknown_worker(self):
        with self.assertRaises(ValueError):
            inspect("unknown",{})
