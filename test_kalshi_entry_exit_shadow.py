import unittest
from kalshi_entry_exit_shadow import parse_book,quotes,fee,size_for,bucket
class Tests(unittest.TestCase):
    def test_book(self):
        q=quotes(parse_book({"orderbook_fp":{"yes_dollars":[[".40","20"]],"no_dollars":[[".58","20"]]}}))
        self.assertEqual(q["yes"]["ask"],.42)
        self.assertEqual(q["no"]["ask"],.60)
    def test_budget(self):
        self.assertEqual(size_for(.50,100),9)
        self.assertEqual(size_for(.50,2),2)
    def test_fee(self):
        self.assertEqual(str(fee(10,.5)),"0.18")
    def test_bucket(self):
        self.assertEqual(bucket(300),"1-5m")
if __name__=="__main__":
    unittest.main()
