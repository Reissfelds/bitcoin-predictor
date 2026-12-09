import unittest
from decimal import Decimal
from paper_competition_ledger import Account

class LedgerTests(unittest.TestCase):
    def setUp(self):
        self.a=Account("test")
        self.args=dict(ticker="synthetic",side="yes",action="buy",qty="10.25",price=".40",liquidity="100",fee=".10",now=1015,opens=1000,closes=1900,start=1000,quote_time=1015)
    def fill(self, **changes):
        self.a.fill(**(self.args | changes))
    def test_roundtrip(self):
        self.fill()
        self.assertEqual(self.a.cash,Decimal("245.80"))
        self.fill(action="sell",price=".60")
        self.assertEqual(self.a.cash,Decimal("251.85"))
    def test_independence(self):
        self.fill()
        self.assertEqual(Account("other").cash,Decimal("250"))
    def test_lockout(self):
        with self.assertRaises(ValueError): self.fill(now=1014,quote_time=1014)
    def test_expiry(self):
        with self.assertRaises(ValueError): self.fill(now=1900,quote_time=1900)
    def test_session_end(self):
        with self.assertRaises(ValueError): self.fill(now=26200,opens=26100,closes=27000,quote_time=26200)
    def test_stale(self):
        with self.assertRaises(ValueError): self.fill(quote_time=1012)
    def test_liquidity(self):
        with self.assertRaises(ValueError): self.fill(liquidity="10")
    def test_cash(self):
        with self.assertRaises(ValueError): self.fill(qty="1000",liquidity="1000")
    def test_no_short(self):
        with self.assertRaises(ValueError): self.fill(action="sell")
    def test_settlement(self):
        self.fill()
        self.a.settle("synthetic","yes")
        self.assertEqual(self.a.cash,Decimal("256.05"))
        self.a.settle("synthetic","yes")
        self.assertEqual(self.a.cash,Decimal("256.05"))
    def test_invalid_fee(self):
        with self.assertRaises(ValueError): self.fill(fee="-1")
    def test_precision(self):
        with self.assertRaises(ValueError): self.fill(qty="1.001")
if __name__=="__main__":
    unittest.main()
