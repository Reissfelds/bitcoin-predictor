"""Offline evaluation of explicit recorded hypothetical instructions and outcomes.
No network access, market polling, or live account writes.
"""
import argparse
import json
from paper_controller import PaperController
from paper_instruction_adapter import adapt
from paper_execution_bridge import timestamp

def evaluate(rows, session, start):
    if not session.startswith("replay-"):
        raise ValueError("replay session required")
    controller=PaperController(":memory:",session,start)
    outcomes=[]
    last=start
    try:
        for row in rows:
            try:
                if row.get("source")!="recorded_replay":
                    raise ValueError("recorded provenance required")
                now=timestamp(row["observed_at"])
                if now<last:
                    raise ValueError("out of order observation")
                last=now
                if row.get("type")=="settlement":
                    if row.get("status") not in ("finalized","settled"):
                        raise ValueError("unresolved outcome")
                    worker,ticker,result=row["worker"],row["ticker"],row["result"]
                    applied=controller.bridge.replay.append("historical-settlement:"+worker+":"+ticker,dict(worker=worker,type="settlement",ticker=ticker,result=result,timestamp=now))
                    outcomes.append(dict(status="settled" if applied else "duplicate",worker=worker))
                else:
                    raw=row["intent"]
                    intent=adapt(raw["worker"],dict(raw,source="recorded_replay"))
                    outcomes.append(controller.process(dict(intent=intent,quote=row.get("quote"),observed_at=now)))
            except (ValueError,KeyError,TypeError,ArithmeticError,AttributeError) as exc:
                outcomes.append(dict(status="rejected",reason=str(exc)))
        return dict(mode="offline_recorded_replay",session=session,execution_enabled=False,outcomes=outcomes,accounts=controller.bridge.report())
    finally:
        controller.close()

if __name__=="__main__":
    p=argparse.ArgumentParser(description=__doc__)
    p.add_argument("events")
    p.add_argument("--session",required=True)
    p.add_argument("--start",required=True,type=float)
    a=p.parse_args()
    with open(a.events,encoding="utf-8") as f:
        rows=[json.loads(line) for line in f if line.strip()]
    print(json.dumps(evaluate(rows,a.session,a.start),allow_nan=False))
