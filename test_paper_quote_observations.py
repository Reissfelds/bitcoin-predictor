import json
import unittest
from paper_quote_observations import normalize_book

def sample(**changes):
    d=dict(event="ENTRY_EXIT_BOOK",ticker="KXBTC15M-26DEC090300-00",at=1796803075.6557178,source_ts=1796803075.4,remaining=124.34428215026855,quotes={"yes":{"bid":.39,"bid_size":4957.41,"ask":.40,"ask_size":70.65},"no":{"bid":.60,"bid_size":70.65,"ask":.61,"ask_size":4957.41}})
    d.update(changes)
    return {"attributes":[{"key":k,"value":json.dumps(v)} for k,v in d.items()]}

class QuoteTests(unittest.TestCase):
    def test_recorded(self):
        r=normalize_book(sample())
        self.assertEqual(r["quotes"]["yes"]["ask"],"0.4")
        self.assertEqual(r["quotes"]["no"]["bid_size"],"70.65")
        self.assertFalse(r["quote_timestamp_verified"])
    def test_crossed(self):
        q={"yes":{"bid":.8,"ask":.4,"bid_size":1,"ask_size":1},"no":{"bid":.6,"ask":.7,"bid_size":1,"ask_size":1}}
        with self.assertRaises(ValueError): normalize_book(sample(quotes=q))
    def test_negative_size(self):
        q={"yes":{"bid":.3,"ask":.4,"bid_size":-1,"ask_size":1},"no":{"bid":.6,"ask":.7,"bid_size":1,"ask_size":1}}
        with self.assertRaises(ValueError): normalize_book(sample(quotes=q))
    def test_out_of_range(self):
        q={"yes":{"bid":.3,"ask":1.1,"bid_size":1,"ask_size":1},"no":{"bid":.6,"ask":.7,"bid_size":1,"ask_size":1}}
        with self.assertRaises(ValueError): normalize_book(sample(quotes=q))
    def test_missing_side(self):
        with self.assertRaises(ValueError): normalize_book(sample(quotes={}))
    def test_expired(self):
        with self.assertRaises(ValueError): normalize_book(sample(remaining=0))
    def test_chronology(self):
        with self.assertRaises(ValueError): normalize_book(sample(at=1))
    def test_ignore(self):
        self.assertIsNone(normalize_book(sample(event="GRAPH_PROXY")))
    def test_duplicate(self):
        r=sample()
        r["attributes"].append(r["attributes"][0])
        with self.assertRaises(ValueError): normalize_book(r)
