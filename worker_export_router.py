"""Read-only export router; preserves differing forecast targets.
No live execution or account access."""
import json
from math import isfinite
from railway_worker_normalizer import normalize

def route(service, row):
    if service == "kalshi-entry-exit-shadow":
        return normalize(row)
    d = {}
    for a in row.get("attributes", []):
        k = a["key"]
        if k in d:
            raise ValueError("duplicate attribute")
        try:
            d[k] = json.loads(a["value"])
        except (ValueError, TypeError):
            d[k] = a["value"]
    events = {"v8-indicator-only-shadow": "INDICATOR_DIRECTION_FORECAST",
              "v8-trend-fusion-shadow": "FUSION_DIRECTION_FORECAST"}
    if service in events and d.get("event") == events[service]:
        origin, due = float(d["origin_ts"]), float(d["due_ts"])
        recorded = float(d["recorded_ts_ms"])/1000
        if not all(map(isfinite, (origin, due, recorded))) or not origin <= recorded < due:
            raise ValueError("invalid timing")
        predictions = d["predictions"]
        if not isinstance(predictions, dict) or any(v not in ("UP","DOWN","WAIT","FLAT") for v in predictions.values()):
            raise ValueError("invalid predictions")
        return dict(worker=service, target_type="reference_price_direction", origin=origin,
                    due=due, recorded=recorded, predictions=predictions, reference_usd=d["reference_usd"])
    if service == "kalshi-trend-shadow" and d.get("event") == "BRTI_PRICE":
        return dict(worker=service, target_type="settlement_projection", ticker=d.get("ticker"),
                    close_ts=d.get("close_ts"), source_ts_ms=d["source_ts_ms"],
                    analysis=d.get("velocity_analysis"))
    if service == "v8-whale-shadow" and d.get("mode") == "shadow":
        return dict(worker=service, target_type="order_flow_observation", timestamp=d["timestamp"],
                    fresh=d.get("fresh"), windows=d["windows"])
    return None
