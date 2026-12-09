"""Read-only normalization of exported Railway entry/exit forecast logs.
Preserves contract side, origin and horizon; never generates orders."""
import json
from math import isfinite

def normalize(row):
    attrs = row.get("attributes", [])
    data = {}
    for attr in attrs:
        if attr["key"] in data:
            raise ValueError("duplicate attribute")
        try:
            data[attr["key"]] = json.loads(attr["value"])
        except (ValueError, TypeError):
            data[attr["key"]] = attr["value"]
    event = data.get("event")
    if event not in ("ENTRY_EXIT_FORECAST", "ENTRY_EXIT_SCORE"):
        return None
    side = data["side"]
    if side not in ("yes", "no"):
        raise ValueError("invalid contract side")
    origin, horizon = float(data["origin"]), float(data["horizon"])
    if not all(map(isfinite, (origin, horizon))) or horizon <= 0:
        raise ValueError("invalid timing")
    record = dict(event=event, worker=data["experiment"], ticker=data["ticker"],
                  side=side, issued_at=origin, due_at=origin+horizon,
                  horizon=horizon, signal=data.get("signal"))
    required = ("predicted_bid", "initial_bid", "actual_bid") if event == "ENTRY_EXIT_SCORE" else ("predicted_bid", "initial_bid")
    if any(key not in data or data[key] is None for key in required):
        raise ValueError("missing required price")
    if not isfinite(record["due_at"]):
        raise ValueError("invalid deadline")
    for key in ("predicted_bid", "initial_bid", "actual_bid"):
        if key in data:
            price = float(data[key])
            if not isfinite(price) or not 0 <= price <= 1:
                raise ValueError("invalid price")
            record[key] = price
    if event == "ENTRY_EXIT_SCORE":
        observed = float(data["observed_at"])
        if not isfinite(observed) or observed < record["due_at"]:
            raise ValueError("invalid observation")
        record["observed_at"] = observed
        record["outcome_delay"] = observed - record["due_at"]
    return record

if __name__ == "__main__":
    import sys
    for line in sys.stdin:
        if line.strip():
            result = normalize(json.loads(line))
            if result is not None:
                print(json.dumps(result))
