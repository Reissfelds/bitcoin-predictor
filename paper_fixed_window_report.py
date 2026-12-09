"""Offline report of recorded shadow hypotheses, not account returns."""
import argparse
import json
import math
from datetime import datetime

def report(rows, start, end, *, complete=False):
    if not math.isfinite(start) or not math.isfinite(end) or end <= start:
        raise ValueError("invalid fixed window")
    unique = {}
    conflicts = set()
    rejected = 0
    for r in rows:
        try:
            if r.get("event") != "ENTRY_EXIT_SCORE":
                continue
            t = float(r["observed_at"])
            if not start <= t < end:
                continue
            k = (r["ticker"], r["side"], float(r["origin"]), int(r["horizon"]))
            if not math.isfinite(k[2]) or k[2] > t or k[3] <= 0:
                raise ValueError("invalid hypothesis")
            if r["signal"] not in ("WAIT", "BUY_NOW_SHADOW"):
                raise ValueError("invalid signal")
            p = float(r["simulated_pnl"])
            if not math.isfinite(p):
                raise ValueError("invalid P/L")
            v = (r["signal"], p)
            if k in unique and unique[k] != v:
                conflicts.add(k)
            unique[k] = v
        except (KeyError, ValueError, TypeError, OverflowError, AttributeError):
            rejected += 1
    values = [v[1] for k,v in unique.items() if k not in conflicts and v[0]=="BUY_NOW_SHADOW"]
    return dict(mode="recorded_shadow_hypotheses", start=start, end=end,
                complete=bool(complete and not conflicts and not rejected),
                unique=len(unique)-len(conflicts), conflicting=len(conflicts),
                rejected=rejected, buy_signals=len(values),
                positive=sum(p>0 for p in values), negative=sum(p<0 for p in values),
                flat=sum(p==0 for p in values), aggregate_hypothetical_pnl=round(math.fsum(values), 2),
                account_return=None, execution_enabled=False)

if __name__ == "__main__":
    p=argparse.ArgumentParser(description=__doc__)
    p.add_argument("records")
    p.add_argument("--start",required=True,type=float)
    p.add_argument("--end",required=True,type=float)
    a=p.parse_args()
    with open(a.records,encoding="utf-8") as f:
        print(json.dumps(report((json.loads(line) for line in f if line.strip()),a.start,a.end),allow_nan=False))
