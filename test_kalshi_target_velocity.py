import unittest
from kalshi_target_velocity import analyze

class VelocityTests(unittest.TestCase):
    def test_rising(self):
        ticks=[(t, 47460+0.8*(t-1000)) for t in range(940,1001)]
        r=analyze(ticks,47500,1120,1000)
        self.assertTrue(r["ready"])
        self.assertAlmostEqual(r["crossing_seconds"],50)
        self.assertAlmostEqual(r["projected_settlement"],47532)
        self.assertEqual(r["projection_direction"],"UP")
        self.assertIsNone(r["calibrated_probability"])
    def test_falling(self):
        r=analyze([(t,47540-0.8*(t-1000)) for t in range(940,1001)],47500,1120,1000)
        self.assertTrue(r["ready"])
        self.assertAlmostEqual(r["crossing_seconds"],50)
        self.assertEqual(r["projection_direction"],"DOWN")
    def test_stale(self):
        self.assertFalse(analyze([(990,47500)],47500,1120,1000)["ready"])
    def test_warmup(self):
        self.assertFalse(analyze([(999,47500),(1000,47501)],47500,1120,1000)["ready"])
    def test_crossing_not_settlement(self):
        r=analyze([(t,47460+0.5*(t-1000)) for t in range(940,1001)],47500,1100,1000)
        self.assertTrue(r["crossing_before_expiry"])
        self.assertEqual(r["projection_direction"],"DOWN")
    def test_conflicting(self):
        self.assertFalse(analyze([(1000,47500),(1000,47501)],47500,1120,1000)["ready"])
    def test_partial_settlement(self):
        r=analyze([(t,47500) for t in range(940,1001)],47500,1030,1000)
        self.assertTrue(r["ready"])
        self.assertAlmostEqual(r["projected_settlement"],47500)
        self.assertEqual(r["signal"],"WAIT")
    def test_expired(self):
        self.assertFalse(analyze([(1000,47500)],47500,1000,1000)["ready"])

if __name__=="__main__":
    unittest.main()
