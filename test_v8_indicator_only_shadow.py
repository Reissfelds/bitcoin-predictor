import unittest
from v8_indicator_only_shadow import indicator_predictions

class IndicatorTests(unittest.TestCase):
    def test_agreement(self):
        d={m:{"histogram":1,"rsi14":60} for m in range(1,16)}
        self.assertTrue(all(v=="UP" for v in indicator_predictions(5,d).values()))
    def test_conflict(self):
        d={m:{"histogram":1,"rsi14":40} for m in range(1,16)}
        self.assertEqual(indicator_predictions(5,d)["agreement"],"WAIT")
    def test_flat(self):
        d={m:{"histogram":0,"rsi14":50} for m in range(1,16)}
        self.assertTrue(all(v=="WAIT" for v in indicator_predictions(5,d).values()))
    def test_down(self):
        d={m:{"histogram":-1,"rsi14":40} for m in range(1,16)}
        self.assertTrue(all(v=="DOWN" for v in indicator_predictions(15,d).values()))

if __name__=="__main__":
    unittest.main()
