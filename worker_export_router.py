"""Read-only export router; preserves differing forecast targets.
No live execution or account access."""
import json
from math import isfinite
from railway_worker_normalizer import normalize

def positive(value):
    if isinstance(value, bool):
        raise ValueError("invalid positive number")
    try:
        number = float(value)
    except (TypeError, ValueError, OverflowError) as exc:
        raise ValueError("invalid positive number") from exc
    if not isfinite(number) or number <= 0:
        raise ValueError("invalid positive number")
    return number

def flow_windows(value):
    if not isinstance(value, dict) or not value:
        raise ValueError("invalid flow windows")
    for duration, window in value.items():
        positive(duration)
        if not isinstance(window, dict) or not isinstance(window.get("warm"), bool):
            raise ValueError("invalid flow window")
        for field in ("buy_usd", "sell_usd", "imbalance", "distinct_taker_orders"):
            raw = window.get(field)
            if isinstance(raw, bool) or not isinstance(raw, (int, float)) or not isfinite(raw):
                raise ValueError("invalid flow metric")
            if field == "imbalance":
                if not -1 <= raw <= 1:
                    raise ValueError("invalid imbalance")
            elif raw < 0 or (field == "distinct_taker_orders" and raw != int(raw)):
                raise ValueError("invalid flow metric")
        if not isinstance(window.get("large_orders"), list):
            raise ValueError("invalid large orders")
    return value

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
        if not isinstance(predictions, dict) or not predictions or any(v not in ("UP","DOWN","WAIT","FLAT") for v in predictions.values()):
            raise ValueError("invalid predictions")
        return dict(worker=service, target_type="reference_price_direction", origin=origin,
                    due=due, recorded=recorded, predictions=predictions, reference_usd=positive(d["reference_usd"]))
    if service == "kalshi-trend-shadow" and d.get("event") == "BRTI_PRICE":
        source = positive(d["source_ts_ms"])
        close = d.get("close_ts")
        if close is not None and positive(close) <= source / 1000:
            raise ValueError("invalid market deadline")
        return dict(worker=service, target_type="settlement_projection", ticker=d.get("ticker"),
                    close_ts=d.get("close_ts"), source_ts_ms=source,
                    analysis=d.get("velocity_analysis"))
    if service == "v8-whale-shadow" and d.get("mode") == "shadow":
        timestamp = positive(d["timestamp"])
        if not isinstance(d.get("fresh"), bool):
            raise ValueError("invalid freshness flag")
        return dict(worker=service, target_type="order_flow_observation", timestamp=timestamp,
                    fresh=d.get("fresh"), windows=flow_windows(d["windows"]))
    return None
