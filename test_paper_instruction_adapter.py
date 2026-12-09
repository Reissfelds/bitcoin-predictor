import unittest
from paper_instruction_adapter import adapt
from paper_replay_coordinator import WORKERS
from test_paper_controller import event
from paper_controller import PaperController

class InstructionTests(unittest.TestCase):
    def message(self,worker=WORKERS[0],**kw):
        return dict(event(worker=worker)["intent"],source="synthetic_fixture",**kw)
    def test_all_workers(self):
        for w in WORKERS:
            self.assertEqual(adapt(w,self.message(w))["worker"],w)
    def test_wait(self):
        w=WORKERS[0]
        self.assertEqual(adapt(w,dict(worker=w,id="wait",action="wait",source="recorded_replay"))["action"],"wait")
    def test_reject_invalid(self):
        w=WORKERS[0]
        for changes in (dict(source="live"),dict(worker=WORKERS[1]),dict(action="forecast"),dict(id=""),dict(qty=0),dict(fee=-1),dict(expires_at=0),dict(side="unknown")):
            m=self.message();m.update(changes)
            with self.subTest(changes=changes),self.assertRaises(ValueError):
                adapt(w,m)
    def test_fixture_roundtrip(self):
        c=PaperController(":memory:","fixture",1000)
        self.addCleanup(c.close)
        w=WORKERS[0]
        for e in (event(w),event(w,"sell","b",1022,".60")):
            e["intent"]=adapt(w,dict(e["intent"],source="synthetic_fixture"))
            self.assertEqual(c.process(e)["status"],"filled")
        self.assertEqual(c.bridge.report()[w]["net_pnl"],"1.80")
