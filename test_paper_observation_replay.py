import json
import tempfile
import unittest
from pathlib import Path
from paper_observation_replay import ObservationReplay
from paper_replay_coordinator import WORKERS

def row(**d):
    return {"attributes":[{"key":k,"value":json.dumps(v)} for k,v in d.items()]}

def samples():
    common=dict(origin_ts=1000,due_ts=1060,recorded_ts_ms=1000100,reference_usd=48000,predictions={"model":"UP"})
    return [
        row(event="ENTRY_EXIT_FORECAST",experiment="entry",ticker="synthetic",side="yes",origin=1000,horizon=2,predicted_bid=.5,initial_bid=.49),
        row(event="INDICATOR_DIRECTION_FORECAST",**common),
        row(event="FUSION_DIRECTION_FORECAST",**common),
        row(event="BRTI_PRICE",source_ts_ms=1000000,close_ts=1900),
        row(mode="shadow",timestamp=1000,fresh=True,windows={"60":{"warm":True,"buy_usd":10,"sell_usd":5,"imbalance":.33,"distinct_taker_orders":2,"large_orders":[]}})
    ]

class ObservationTests(unittest.TestCase):
    def setUp(self):
        self.tmp=tempfile.TemporaryDirectory()
        self.path=str(Path(self.tmp.name)/"test.sqlite")
        self.r=ObservationReplay(self.path,"test",1000)
        self.addCleanup(self.tmp.cleanup)
        self.addCleanup(lambda:self.r.close())
    def test_five_workers(self):
        for w,s in zip(WORKERS,samples()):
            self.assertTrue(self.r.ingest(w,"1",s))
        self.assertTrue(all(x["observations"]==1 and x["account"]["cash"]=="250" for x in self.r.report().values()))
    def test_restart(self):
        self.r.ingest(WORKERS[0],"1",samples()[0])
        expected=self.r.report()
        self.r.close()
        self.r=ObservationReplay(self.path,"test",1000)
        self.assertEqual(self.r.report(),expected)
    def test_duplicate(self):
        self.assertTrue(self.r.ingest(WORKERS[0],"1",samples()[0]))
        self.assertFalse(self.r.ingest(WORKERS[0],"1",samples()[0]))
        self.assertEqual(self.r.report()[WORKERS[0]]["observations"],1)
    def test_conflict(self):
        self.r.ingest(WORKERS[0],"1",samples()[0])
        changed=samples()[0]
        for a in changed["attributes"]:
            if a["key"]=="side": a["value"]='"no"'
        with self.assertRaises(ValueError): self.r.ingest(WORKERS[0],"1",changed)
        self.assertEqual(self.r.report()[WORKERS[0]]["observations"],1)
    def test_ignore(self):
        self.assertFalse(self.r.ingest(WORKERS[0],"1",row(event="unrelated")))
    def test_invalid_worker(self):
        with self.assertRaises(ValueError): self.r.ingest("unknown","1",samples()[0])
    def test_invalid_id(self):
        with self.assertRaises(ValueError): self.r.ingest(WORKERS[0],"",samples()[0])
    def test_invalid_record(self):
        with self.assertRaises(ValueError): self.r.ingest(WORKERS[3],"1",row(event="BRTI_PRICE",source_ts_ms=-1))
        self.assertEqual(self.r.report()[WORKERS[3]]["observations"],0)
    def test_separate_sessions(self):
        self.r.ingest(WORKERS[0],"1",samples()[0])
        other=ObservationReplay(self.path,"other",1000)
        try: self.assertEqual(other.report()[WORKERS[0]]["observations"],0)
        finally: other.close()
    def test_observations_do_not_fill(self):
        self.r.ingest(WORKERS[0],"1",samples()[0])
        a=self.r.report()[WORKERS[0]]["account"]
        self.assertEqual(a["journal"],[])
        self.assertEqual(a["positions"],[])
