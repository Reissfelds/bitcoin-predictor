import unittest
from test_paper_quote_observations import sample
from paper_quote_provenance import assess

class ProvenanceTests(unittest.TestCase):
    def test_index_not_quote_age(self):
        r=assess(sample(request_ms=65))
        self.assertEqual(r["index_age_ms"],"255.7178000")
        self.assertIsNone(r["exchange_quote_age_ms"])
        self.assertFalse(r["quote_timestamp_verified"])
    def test_request_duration(self):
        self.assertEqual(assess(sample(request_ms=65))["request_duration_ms"],"65")
    def test_missing_duration(self):
        self.assertIsNone(assess(sample())["request_duration_ms"])
    def test_negative_duration(self):
        with self.assertRaises(ValueError): assess(sample(request_ms=-1))
    def test_unrelated(self):
        self.assertIsNone(assess(sample(event="GRAPH_PROXY")))
