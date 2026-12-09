import unittest,tempfile,os
from decimal import Decimal
from paper_worker_decision import normalize_book,decide
from paper_execution_bridge import ExecutionBridge
from paper_official_settlement import reconcile
from paper_replay_coordinator import WORKERS

class FullCycle(unittest.TestCase):
    def test_five_accounts_buy_sell_settle_restart(self):
        with tempfile.TemporaryDirectory() as tmp:
            path=os.path.join(tmp,"test.sqlite")
            b=ExecutionBridge(path,"fixture-cycle",100)
            ticker="KXBTC15M-FIXTURE"
            def quote(t):
                return normalize_book(dict(ticker=ticker,execution_enabled=False,recent_update=True,exchange_update_ms=t*1000,received_ms=t*1000,levels={"yes":[[".40","100"]],"no":[[".50","100"]]}),100,200,t)
            def intent(w,action,t):
                return dict(worker=w,source="paper_experiment",action=action,side="yes",ticker=ticker,id=action,issued_at=t-1,expires_at=t+2)
            try:
                for w in WORKERS:
                    q=quote(120)
                    i=decide(w,intent(w,"buy",120),q,b.replay.snapshot()[w],120)
                    self.assertEqual(i["action"],"buy")
                    self.assertTrue(b.execute(i,q,120))
                w=WORKERS[0]
                q=quote(130)
                i=decide(w,intent(w,"sell",130),q,b.replay.snapshot()[w],130)
                self.assertTrue(b.execute(i,q,130))
                self.assertEqual(reconcile(b.replay,lambda t:"yes",lambda:199),0)
                self.assertEqual(reconcile(b.replay,lambda t:"yes",lambda:201),4)
                self.assertEqual(reconcile(b.replay,lambda t:"yes",lambda:202),0)
                before=b.replay.snapshot()
                self.assertTrue(all(not a["positions"] for a in before.values()))
                self.assertLess(Decimal(before[w]["cash"]),250)
                self.assertTrue(all(Decimal(before[x]["cash"])>250 for x in WORKERS[1:]))
            finally: b.close()
            b=ExecutionBridge(path,"fixture-cycle",100)
            try: self.assertEqual(b.replay.snapshot(),before)
            finally: b.close()
