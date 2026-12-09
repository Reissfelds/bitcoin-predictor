"""Read-only historical BRTI observations. No executable quote inference."""
import json
from decimal import Decimal, InvalidOperation

def positive(value):
    if isinstance(value,bool):
        raise ValueError("invalid number")
    try:
        result=Decimal(str(value))
    except (InvalidOperation,ValueError,TypeError) as exc:
        raise ValueError("invalid number") from exc
    if not result.is_finite() or result<=0:
        raise ValueError("invalid number")
    return result

def normalize_market(row):
    fields={}
    for attr in row.get("attributes",[]):
        key=attr["key"]
        if key in fields:
            raise ValueError("duplicate field")
        try:
            fields[key]=json.loads(attr["value"])
        except (ValueError,TypeError):
            fields[key]=attr["value"]
    if fields.get("event")!="BRTI_PRICE":
        return None
    ticker=fields.get("ticker")
    if not isinstance(ticker,str) or not ticker.strip():
        raise ValueError("missing ticker")
    source=positive(fields["source_ts_ms"])
    received=positive(fields["received_ts_ms"])
    close=positive(fields["close_ts"])
    if received<source or close*1000<=source:
        raise ValueError("invalid chronology")
    return dict(ticker=ticker,source_ts_ms=str(source),received_ts_ms=str(received),
                close_ts=str(close),index_price_usd=str(positive(fields["price_usd"])),
                target_usd=str(positive(fields["target_usd"])),
                remaining_ms=str(close*1000-source),observation_type="index_only",
                executable_quote=False)
