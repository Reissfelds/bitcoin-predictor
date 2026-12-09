import unittest
from unittest.mock import patch
from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PrivateKey
from cryptography.hazmat.primitives.serialization import Encoding, PrivateFormat, NoEncryption
from kalshi_orderbook_collector import credentials, subscription, process
from paper_exchange_book import Book
from test_paper_exchange_book import snapshot, delta

class CollectorTests(unittest.TestCase):
    def test_subscription(self):
        self.assertEqual(subscription("FIXTURE"),{"id":1,"cmd":"subscribe","params":{"channels":["orderbook_delta"],"market_tickers":["FIXTURE"]}})
    def test_frames(self):
        b=Book("FIXTURE")
        self.assertIsNone(process(b,{"type":"subscribed"},1000))
        self.assertFalse(process(b,snapshot(),1001)["recent_update"])
        r=process(b,delta(),1101)
        self.assertEqual(r["exchange_update_ms"],1090)
        self.assertFalse(r["execution_enabled"])
    def test_gap(self):
        b=Book("FIXTURE")
        process(b,snapshot(),1001)
        with self.assertRaises(ValueError):
            process(b,delta(seq=4),1101)
        self.assertIsNone(b.levels)
    def test_subscription_error(self):
        with self.assertRaises(ValueError):
            process(Book("FIXTURE"),{"type":"error"},1000)
    def test_credentials(self):
        k=Ed25519PrivateKey.generate()
        pem=k.private_bytes(Encoding.PEM,PrivateFormat.PKCS8,NoEncryption()).decode()
        with patch.dict("os.environ",{"KALSHI_API_KEY_ID":"fixture","KALSHI_PRIVATE_KEY":pem}):
            ident,key=credentials()
            self.assertEqual(ident,"fixture")
            self.assertEqual(key.sign(b"fixture"),k.sign(b"fixture"))
    def test_missing_credentials(self):
        with patch.dict("os.environ",{"KALSHI_API_KEY_ID":"","KALSHI_PRIVATE_KEY":""}):
            with self.assertRaises(ValueError):
                credentials()
