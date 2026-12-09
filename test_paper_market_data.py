import unittest, json
from unittest.mock import patch, MagicMock
from paper_simulator_service import read_market_data

class MarketDataTests(unittest.TestCase):
    def check(self, **changes):
        data=dict(ticker="FIXTURE",sequence=1,exchange_update_ms=9900,recent_update=True,execution_enabled=False,levels={"yes":[["0.4","2"]],"no":[["0.5","3"]]})
        data.update(changes)
        response=MagicMock()
        response.__enter__.return_value.read.return_value=json.dumps(data).encode()
        with patch("paper_simulator_service.urlopen",return_value=response),patch("paper_simulator_service.time.time_ns",return_value=10000000000):
            return read_market_data("http://fixture/quote")
    def test_fresh(self):
        self.assertEqual(self.check()["ticker"],"FIXTURE")
    def test_stale(self):
        with self.assertRaises(ValueError): self.check(exchange_update_ms=7000)
    def test_future(self):
        with self.assertRaises(ValueError): self.check(exchange_update_ms=10001)
    def test_execution(self):
        with self.assertRaises(ValueError): self.check(execution_enabled=True)
    def test_missing_depth(self):
        with self.assertRaises(ValueError): self.check(levels=None)
    def test_not_recent(self):
        with self.assertRaises(ValueError): self.check(recent_update=False)
