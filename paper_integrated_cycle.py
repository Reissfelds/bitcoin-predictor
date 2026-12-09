"""Local-only integration of experimental instructions, quotes and ledger.
No broker clients, network calls, or exchange orders.
"""
from paper_worker_policies import proposed_action
from paper_worker_decision import normalize_book, decide
from paper_execution_bridge import timestamp
from paper_replay_coordinator import WORKERS

class IntegratedCycle:
    def __init__(self, bridge, duration=300):
        self.bridge=bridge
        self.duration=timestamp(duration)
        if not 0<self.duration<=25200:
            raise ValueError("invalid test duration")

    def process(self, worker, observation, book, opens, closes, now):
        if worker not in WORKERS:
            raise ValueError("unknown worker")
        now=timestamp(now)
        replay=self.bridge.replay
        if not replay.start<=now<replay.start+self.duration:
            return {"status":"outside_window"}
        signal=proposed_action(worker,observation,book.get("ticker"),now)
        if signal["action"]=="wait":
            return {"status":"wait"}
        event_id=worker+":"+signal["id"]
        if replay.db.execute("SELECT 1 FROM events WHERE session=? AND id=?",(replay.session,event_id)).fetchone():
            return {"status":"duplicate"}
        try:
            quote=normalize_book(book,opens,closes,now)
            intent=decide(worker,signal,quote,replay.snapshot()[worker],now)
            if intent["action"]=="wait":
                return {"status":"wait"}
            filled=self.bridge.execute(intent,quote,now)
            return {"status":"filled" if filled else "duplicate","action":intent["action"],"worker":worker}
        except (ValueError,KeyError,TypeError,ArithmeticError) as exc:
            return {"status":"rejected","reason":str(exc)}
