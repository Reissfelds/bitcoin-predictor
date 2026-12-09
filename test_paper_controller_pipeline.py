import io
import json
import tempfile
import unittest
from pathlib import Path
from paper_controller_pipeline import run
from paper_replay_coordinator import WORKERS
from test_paper_controller import event

def fixture(**kwargs):
    return dict(event(**kwargs),source="synthetic_fixture")

def stream(events):
    return io.StringIO("\n".join(json.dumps(e) for e in events))

class PipelineTests(unittest.TestCase):
    def test_roundtrips(self):
        events=[e for w in WORKERS for e in (fixture(worker=w),fixture(worker=w,action="sell",ident="b",now=1022,price=".60"))]
        r=run(stream(events),":memory:","replay-fixture",1000)
        self.assertEqual(r["mode"],"offline_replay")
        self.assertEqual([x["status"] for x in r["outcomes"]],["filled"]*10)
        self.assertTrue(all(a["net_pnl"]=="1.80" for a in r["accounts"].values()))
    def test_bad_input_and_recovery(self):
        good=fixture()
        s=io.StringIO("bad json\n{}\n"+json.dumps(dict(good,source="live"))+"\n"+json.dumps(good)+"\n")
        r=run(s,":memory:","replay-fixture",1000)
        self.assertEqual([x["status"] for x in r["outcomes"]],["rejected"]*3+["filled"])
    def test_duplicate_and_persistence(self):
        with tempfile.TemporaryDirectory() as d:
            path=str(Path(d)/"fixture.db")
            e=fixture()
            run(stream([e]),path,"replay-fixture",1000)
            r=run(stream([e]),path,"replay-fixture",1000)
            self.assertEqual(r["outcomes"][0]["status"],"duplicate")
            self.assertEqual(r["accounts"][WORKERS[0]]["fills"],1)
            other=run(stream([]),path,"replay-other",1000)
            self.assertTrue(all(a["fills"]==0 for a in other["accounts"].values()))
    def test_session_guard(self):
        with self.assertRaises(ValueError):
            run(stream([]),":memory:","readiness-only",1000)
    def test_wait_and_missing_instruction(self):
        r=run(stream([{"source":"recorded_replay","intent":{"worker":WORKERS[0],"action":"wait","id":"wait-1"}},{"source":"recorded_replay","observation":{}}]),":memory:","replay-fixture",1000)
        self.assertEqual([x["status"] for x in r["outcomes"]],["wait","rejected"])
        self.assertTrue(all(a["fills"]==0 for a in r["accounts"].values()))

    def test_adapter_enforced(self):
        bad=fixture()
        bad["intent"]["source"]="live"
        invalid=fixture()
        invalid["intent"]["id"]=""
        r=run(stream([bad,invalid,fixture()]),":memory:","replay-adapter",1000)
        self.assertEqual([x["status"] for x in r["outcomes"]],["rejected","rejected","filled"])
