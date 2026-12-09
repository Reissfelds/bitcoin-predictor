"""Offline paper controller for recorded or synthetic research events.
No networking, exchange orders, credentials or live execution.
"""
from paper_execution_bridge import ExecutionBridge
from paper_replay_coordinator import WORKERS

class PaperController:
    def __init__(self, path, session, start):
        self.bridge = ExecutionBridge(path, session, start)

    def process(self, event):
        if not isinstance(event, dict):
            raise ValueError("invalid event")
        intent = event["intent"]
        if not isinstance(intent, dict):
            raise ValueError("invalid instruction object")
        if intent.get("worker") not in WORKERS:
            raise ValueError("unknown worker")
        if intent.get("action") == "wait":
            return {"status":"wait","worker":intent["worker"]}
        # Recorded quote fixtures must preserve their original timestamps.
        executed = self.bridge.execute(intent, event["quote"], event["observed_at"])
        return {"status":"filled" if executed else "duplicate","worker":intent["worker"]}

    def replay(self, events):
        outcomes = []
        for event in events:
            try:
                outcomes.append(self.process(event))
            except (ValueError, KeyError, TypeError, ArithmeticError) as exc:
                outcomes.append({"status":"rejected","reason":str(exc)})
        return {"outcomes":outcomes,"accounts":self.bridge.report()}

    def close(self):
        self.bridge.close()
