import json
import unittest
from paper_market_observations import normalize_market

def sample(**changes):
    d=dict(event="BRTI_PRICE",ticker="KXBTC15M-26DEC090300-00",source_ts_ms=1796802924200,received_ts_ms=1796802924263,close_ts=1796803200,price_usd="48305.61000000",target_usd="48278.6")
    d.update(changes)
    return {"attributes":[dict(key=k,value=json.dumps(v)) for k,v in d.items()]}

class MarketTests(unittest.TestCase):
    def test_recorded_sample(self):
        r=normalize_market(sample())
        self.assertEqual(r["remaining_ms"],"275800")
        self.assertEqual(r["index_price_usd"],"48305.61000000")
        self.assertFalse(r["executable_quote"])
    def test_graph_not_quote(self):
        self.assertIsNone(normalize_market(sample(event="GRAPH_PROXY")))
    def test_negative(self):
        with self.assertRaises(ValueError): normalize_market(sample(price_usd="-1"))
    def test_nan(self):
        with self.assertRaises(ValueError): normalize_market(sample(target_usd="NaN"))
    def test_expired(self):
        with self.assertRaises(ValueError): normalize_market(sample(close_ts=1796802924))
    def test_received_before_source(self):
        with self.assertRaises(ValueError): normalize_market(sample(received_ts_ms=1796802924199))
    def test_missing_ticker(self):
        with self.assertRaises(ValueError): normalize_market(sample(ticker=""))
    def test_duplicate(self):
        r=sample()
        r["attributes"].append(r["attributes"][0])
        with self.assertRaises(ValueError): normalize_market(r)
