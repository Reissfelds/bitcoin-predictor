import unittest
from unittest.mock import patch
from paper_worker_publisher import Publisher
from queue import Queue
class PublisherTests(unittest.TestCase):
    def setUp(self):
        with patch.dict("os.environ",{"PAPER_OBSERVE_URL":"","PAPER_TOKEN":""}):
            self.p=Publisher("fixture")
        self.p.url="http://fixture.invalid"
        self.p.token="fixture"
    def test_burst(self):
        for i in range(100):
            self.p.publish({"event":"forecast","i":i})
        self.assertEqual(self.p.queue.qsize(),100)
        self.assertEqual([self.p.queue.get_nowait()["i"] for _ in range(100)],list(range(100)))
    def test_overflow(self):
        self.p.queue=Queue(maxsize=1)
        with patch("builtins.print") as log:
            self.p.publish({"event":"a"})
            self.p.publish({"event":"b"})
            self.assertEqual(self.p.dropped,1)
            log.assert_called_once()
    def test_benchmark_filter(self):
        self.p.publish({"event":"BRTI_PRICE"})
        self.assertTrue(self.p.queue.empty())
