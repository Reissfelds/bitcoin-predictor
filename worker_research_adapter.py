"""Offline research adapter for exported worker forecast records.
No network access, credentials, order generation, or live execution.
"""
import json
from collections import defaultdict
from math import isfinite

def evaluate(records, max_outcome_delay=0.25):
    """Score timestamped forecasts against subsequently recorded outcomes."""
    if not isfinite(max_outcome_delay) or max_outcome_delay < 0:
        raise ValueError("invalid outcome tolerance")
    pending = {}
    seen = set()
    results = defaultdict(lambda: {"correct": 0, "incorrect": 0, "abstained": 0})
    for row in records:
        kind = row["event"]
        if kind == "forecast":
            worker, ticker, horizon = row["worker"], row["ticker"], row["horizon"]
            issued, due = float(row["issued_at"]), float(row["due_at"])
            if not all(map(isfinite, (issued, due))) or issued >= due:
                raise ValueError("invalid forecast timestamps")
            key = (worker, ticker, horizon, issued, due)
            if key in seen:
                raise ValueError("duplicate forecast")
            direction = row["direction"]
            if direction not in ("UP", "DOWN", "WAIT"):
                raise ValueError("invalid direction")
            seen.add(key)
            pending[key] = (direction, due)
        elif kind == "outcome":
            actual = row["direction"]
            observed = float(row["observed_at"])
            if actual not in ("UP", "DOWN") or not isfinite(observed):
                raise ValueError("invalid outcome")
            for key, (prediction, due) in list(pending.items()):
                if key[1:3] != (row["ticker"], row["horizon"]) or not due <= observed <= due + max_outcome_delay:
                    continue
                label = "abstained" if prediction == "WAIT" else ("correct" if prediction == actual else "incorrect")
                results[key[0]][label] += 1
                del pending[key]
        else:
            raise ValueError("unknown event")
    return {"workers": dict(results), "unscored": len(pending)}

if __name__ == "__main__":
    import sys
    with open(sys.argv[1], encoding="utf-8") as source:
        print(json.dumps(evaluate(json.loads(line) for line in source if line.strip()), indent=2))
