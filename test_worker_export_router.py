import json
import unittest
from worker_export_router import route
def row(**fields):
    return {"attributes":[{"key":k,"value":json.dumps(v)} for k,v in fields.items()]}
class RouterTests(unittest.TestCase):
    def test_indicator(self):
        r=route("v8-indicator-only-shadow",row(event="INDICATOR_DIRECTION_FORECAST",origin_ts=100,due_ts=160,recorded_ts_ms=100100,predictions={"macd":"UP"},reference_usd=48000))
        self.assertEqual(r["target_type"],"reference_price_direction")
    def test_fusion(self):
        r=route("v8-trend-fusion-shadow",row(event="FUSION_DIRECTION_FORECAST",origin_ts=100,due_ts=160,recorded_ts_ms=100100,predictions={"fusion":"DOWN"},reference_usd=48000))
        self.assertEqual(r["predictions"]["fusion"],"DOWN")
    def test_entry(self):
        r=route("kalshi-entry-exit-shadow",row(event="ENTRY_EXIT_FORECAST",experiment="entry",ticker="synthetic",side="yes",origin=100,horizon=2,predicted_bid=.5,initial_bid=.49))
        self.assertEqual(r["due_at"],102)
    def test_trend(self):
        r=route("kalshi-trend-shadow",row(event="BRTI_PRICE",source_ts_ms=100000,close_ts=160))
        self.assertEqual(r["source_ts_ms"],100000)
    def test_whale(self):
        r=route("v8-whale-shadow",row(mode="shadow",timestamp=100,fresh=True,windows={"60":{"warm":True,"buy_usd":10,"sell_usd":5,"imbalance":.33,"distinct_taker_orders":2,"large_orders":[]}}))
        self.assertEqual(r["target_type"],"order_flow_observation")
    def test_empty(self):
        with self.assertRaises(ValueError):
            route("v8-indicator-only-shadow",row(event="INDICATOR_DIRECTION_FORECAST",origin_ts=100,due_ts=160,recorded_ts_ms=100100,predictions={},reference_usd=48000))
    def test_negative(self):
        with self.assertRaises(ValueError):
            route("v8-trend-fusion-shadow",row(event="FUSION_DIRECTION_FORECAST",origin_ts=100,due_ts=160,recorded_ts_ms=100100,predictions={"fusion":"UP"},reference_usd=-1))
    def test_bad_trend(self):
        with self.assertRaises(ValueError):
            route("kalshi-trend-shadow",row(event="BRTI_PRICE",source_ts_ms=-1))
    def test_bad_whale(self):
        with self.assertRaises(ValueError):
            route("v8-whale-shadow",row(mode="shadow",timestamp=-1,fresh=True,windows={}))
    def test_bad_flow(self):
        with self.assertRaises(ValueError):
            route("v8-whale-shadow",row(mode="shadow",timestamp=100,fresh=True,windows={"60":{}}))
