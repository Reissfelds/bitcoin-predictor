import unittest
from paper_recorded_strategy_research import label,summarize
from paper_replay_coordinator import WORKERS

class RecordedResearchTests(unittest.TestCase):
    def row(self,i,event,predictions):
        return dict(worker=WORKERS[i],source="recorded_replay",observation=dict(event=event,predictions=predictions))
    def test_indicator(self):
        r=self.row(1,"INDICATOR_DIRECTION_FORECAST",{"agreement":"UP"})
        self.assertEqual(label(r["worker"],r)["scope"],"reference_direction")
        self.assertEqual(label(r["worker"],r)["label"],"UP")
    def test_fusion_direction(self):
        r=self.row(2,"FUSION_DIRECTION_FORECAST",{"fusion":"DOWN"})
        self.assertEqual(label(r["worker"],r)["label"],"DOWN")
    def test_fusion_contract(self):
        r=self.row(2,"SHADOW_FORECAST",{"fusion_confirmed_velocity":"UP"})
        self.assertEqual(label(r["worker"],r)["scope"],"contract_projection")
    def test_trend(self):
        r=self.row(3,"SHADOW_FORECAST",{"velocity_all_trends_gate":"DOWN"})
        self.assertEqual(label(r["worker"],r)["label"],"DOWN")
    def test_whale(self):
        r=self.row(4,"snapshot",{})
        self.assertEqual(label(r["worker"],r)["label"],"WAIT")
    def test_provenance(self):
        r=self.row(1,"INDICATOR_DIRECTION_FORECAST",{})
        r["source"]="live"
        with self.assertRaises(ValueError): label(r["worker"],r)
    def test_invalid_label(self):
        r=self.row(1,"INDICATOR_DIRECTION_FORECAST",{"agreement":"BUY"})
        self.assertEqual(label(r["worker"],r)["label"],"WAIT")
    def test_summary(self):
        r=self.row(1,"INDICATOR_DIRECTION_FORECAST",{"agreement":"UP"})
        self.assertEqual(summarize([r,r])[0]["count"],2)
        self.assertFalse(label(r["worker"],r)["execution_enabled"])
