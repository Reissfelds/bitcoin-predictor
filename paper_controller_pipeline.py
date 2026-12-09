"""Offline JSONL replay connection. Never polls markets or submits orders."""
import argparse
import json
from paper_controller import PaperController
from paper_instruction_adapter import adapt

def run(stream, path, session, start):
    if not session.startswith("replay-"):
        raise ValueError("replay session required")
    controller = PaperController(path, session, start)
    try:
        outcomes = []
        for line in stream:
            if not line.strip():
                continue
            try:
                event = json.loads(line)
                if not isinstance(event, dict) or event.get("source") not in ("synthetic_fixture", "recorded_replay"):
                    raise ValueError("explicit replay provenance required")
                if not isinstance(event.get("intent"), dict):
                    raise ValueError("explicit paper instruction required")
                intent = event['intent']
                if intent.get('source', event['source']) != event['source']:
                    raise ValueError('instruction provenance mismatch')
                event['intent'] = adapt(intent.get('worker'), dict(intent, source=event['source']))
                outcomes.append(controller.process(event))
            except (ValueError, KeyError, TypeError, ArithmeticError) as exc:
                outcomes.append({"status":"rejected","reason":str(exc)})
        return {"mode":"offline_replay","session":session,"outcomes":outcomes,"accounts":controller.bridge.report()}
    finally:
        controller.close()

if __name__ == "__main__":
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument("events")
    p.add_argument("--database", required=True)
    p.add_argument("--session", required=True)
    p.add_argument("--start", required=True,type=float)
    a = p.parse_args()
    with open(a.events,encoding="utf-8") as f:
        print(json.dumps(run(f,a.database,a.session,a.start),allow_nan=False))
