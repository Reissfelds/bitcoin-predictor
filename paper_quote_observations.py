"""Read-only validation of recorded contract book observations."""
import json
from decimal import Decimal, InvalidOperation

def number(value, low=0, high=None):
    if isinstance(value,bool):
        raise ValueError("boolean number")
    try:
        d=Decimal(str(value))
    except (InvalidOperation, ValueError, TypeError) as exc:
        raise ValueError("invalid number") from exc
    if not d.is_finite() or d<low or (high is not None and d>high):
        raise ValueError("out of range")
    return d

def normalize_book(row):
    d={}
    for a in row.get("attributes",[]):
        k=a["key"]
        if k in d:
            raise ValueError("duplicate attribute")
        try:
            d[k]=json.loads(a["value"])
        except (ValueError,TypeError):
            d[k]=a["value"]
    if d.get("event")!="ENTRY_EXIT_BOOK":
        return None
    ticker=d.get("ticker")
    if not isinstance(ticker,str) or not ticker.strip():
        raise ValueError("missing ticker")
    at=number(d["at"])
    source=number(d["source_ts"])
    remaining=number(d["remaining"])
    if source<=0 or at<source or remaining<=0:
        raise ValueError("invalid timing")
    quotes=d["quotes"]
    if not isinstance(quotes,dict) or set(quotes)!={"yes","no"}:
        raise ValueError("invalid sides")
    result={}
    for side,q in quotes.items():
        bid=number(q["bid"],high=1)
        ask=number(q["ask"],high=1)
        bs=number(q["bid_size"])
        az=number(q["ask_size"])
        if bid>ask:
            raise ValueError("crossed book")
        result[side]=dict(bid=str(bid),ask=str(ask),bid_size=str(bs),ask_size=str(az))
    return dict(ticker=ticker,observed_at=str(at),index_source_ts=str(source),
                remaining_seconds=str(remaining),quotes=result,
                quote_timestamp_verified=False,record_type="recorded_book")
