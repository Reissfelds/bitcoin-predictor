import unittest
from v8_trend_fusion_shadow import ema,rsi14,indicator,completed_closes,predictions_for

class TrendFusionTests(unittest.TestCase):
    def test_rsi(self):
        self.assertEqual(rsi14(list(range(1,80))),100)
        self.assertEqual(rsi14(list(range(80,1,-1))),0)
        self.assertEqual(rsi14([100]*60),50)
    def test_flat_macd(self):
        self.assertAlmostEqual(indicator([100]*70)["histogram"],0)
    def test_closed_alignment(self):
        candles={t:(1,1,1,float(t+100),1) for t in range(0,1200*60,60)}
        x=completed_closes(candles,15,1199*60)
        self.assertEqual(x[-1],(1185*60-60)+100)
    def test_missing_flow_wait(self):
        d={m:{"histogram":1,"rsi14":60} for m in range(1,16)}
        p,_=predictions_for(5,d,None,1)
        self.assertEqual(p["fusion"],"WAIT")
        self.assertEqual(p["macd_rsi"],"UP")

if __name__=="__main__":
    unittest.main()
