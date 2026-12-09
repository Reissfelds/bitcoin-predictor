"""Paper research only. No brokerage clients or order submission.
Require explicit worker-specific experimental signals; never infer contract
probability from a generic price-direction forecast.
"""
from decimal import Decimal, ROUND_DOWN, ROUND_CEILING
from paper_execution_bridge import num, timestamp
from paper_replay_coordinator import WORKERS

D=Decimal
CENT=D("0.01")

def fee_estimate(qty, price, rate):
    q,p,r=map(num,(qty,price,rate))
    if q<=0 or not 0<p<1 or not 0<=r<=1:
        raise ValueError("invalid hypothetical fee inputs")
    return (r*q*p*(1-p)).quantize(CENT,rounding=ROUND_CEILING)

def normalize_book(report, opens, closes, now):
    now,opens,closes=map(timestamp,(now,opens,closes))
    if report.get("execution_enabled") is not False or report.get("recent_update") is not True:
        raise ValueError("diagnostic book unavailable")
    qt=timestamp(report["exchange_update_ms"])/1000
    received=timestamp(report["received_ms"])/1000
    if not qt<=received<=now or now-qt>2 or not opens+15<=now<closes:
        raise ValueError("stale or closed market")
    tops={}
    for side in ("yes","no"):
        levels=[(num(p),num(q)) for p,q in report["levels"][side]]
        if not levels or any(not 0<p<1 or q<=0 for p,q in levels):
            raise ValueError("invalid or empty depth")
        tops[side]=max(levels)
    if tops["yes"][0]+tops["no"][0]>1:
        raise ValueError("crossed book")
    quotes={}
    for side,other in (("yes","no"),("no","yes")):
        bid,bsize=tops[side]
        opp,asize=tops[other]
        quotes[side]=dict(bid=str(bid),ask=str(1-opp),bid_size=str(bsize),ask_size=str(asize))
    return dict(ticker=report["ticker"],exchange_timestamp_verified=True,exchange_ts=qt,received_at=received,opens=opens,closes=closes,quotes=quotes)

def decide(worker, signal, quote, account, now, *, budget="5", fee_rate="0.07"):
    """Translate an explicit experimental action into a bounded paper intent.
    Fee rate is a configurable assumption, not an official fee schedule.
    No signal or unsupported signal means wait.
    """
    if worker not in WORKERS:
        raise ValueError("unknown worker")
    wait=dict(worker=worker,action="wait")
    if not isinstance(signal,dict) or signal.get("worker")!=worker or signal.get("source")!="paper_experiment":
        return wait
    action=signal.get("action")
    if action not in ("buy","sell") or signal.get("ticker")!=quote.get("ticker"):
        return wait
    side=signal.get("side")
    if side not in ("yes","no"):
        return wait
    now=timestamp(now)
    issued=timestamp(signal["issued_at"])
    expires=timestamp(signal["expires_at"])
    if not issued<=quote["exchange_ts"]<=quote["received_at"]<=now<expires or now-quote["exchange_ts"]>2:
        return wait
    if not quote["opens"]+15<=now<quote["closes"]:
        return wait
    book=quote["quotes"][side]
    price=num(book["ask" if action=="buy" else "bid"])
    depth=num(book["ask_size" if action=="buy" else "bid_size"])
    rate=num(fee_rate)
    if not 0<price<1 or not 0<=rate<=1 or depth<=0:
        return wait
    if action=="buy":
        cash=min(num(account["cash"]),num(budget))
        if cash<=CENT:
            return wait
        qty=min(depth,(cash-CENT)/(price+rate*price*(1-price)))
    else:
        qty=min(depth,sum((num(p["qty"]) for p in account["positions"] if p["ticker"]==quote["ticker"] and p["side"]==side),D(0)))
    qty=qty.quantize(CENT,rounding=ROUND_DOWN)
    if qty<=0:
        return wait
    fee=fee_estimate(qty,price,rate)
    if action=="buy" and qty*price+fee>cash:
        return wait
    if action=="sell" and qty*price<fee:
        return wait
    ident=signal.get("id")
    if not isinstance(ident,str) or not ident.strip():
        return wait
    return dict(worker=worker,id=ident,action=action,side=side,ticker=quote["ticker"],issued_at=issued,expires_at=expires,qty=str(qty),fee=str(fee))
