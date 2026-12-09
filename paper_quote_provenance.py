"""Read-only assessment of recorded book timing provenance.
Index timestamps and request duration are not exchange quote timestamps.
"""
from decimal import Decimal
from paper_quote_observations import number, normalize_book

def assess(row):
    book=normalize_book(row)
    if book is None:
        return None
    attrs={a["key"]:a["value"] for a in row["attributes"]}
    import json
    request=number(json.loads(attrs["request_ms"])) if "request_ms" in attrs else None
    at=number(book["observed_at"])
    source=number(book["index_source_ts"])
    return dict(book=book,index_age_ms=str((at-source)*1000),
                request_duration_ms=None if request is None else str(request),
                exchange_quote_age_ms=None,quote_timestamp_verified=False,
                timing_status="unverified_exchange_timestamp")
