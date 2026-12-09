"""Paper-only adapter. No exchange order submission or credentials.
Inputs must originate from trusted worker and quote adapters.
A quote's timestamp must be exchange-sourced, not an index timestamp.
"""
from decimal import Decimal, InvalidOperation
from math import isfinite
from paper_replay_coordinator import Replay, WORKERS

def num(value):
    if isinstance(value, bool):
        raise ValueError("invalid numeric value")
    try:
        d = Decimal(str(value))
    except (InvalidOperation, TypeError, ValueError) as exc:
        raise ValueError("invalid numeric value") from exc
    if not d.is_finite():
        raise ValueError("nonfinite value")
    return d

def timestamp(value):
    if isinstance(value, bool) or not isinstance(value, (int, float)) or not isfinite(value) or value < 0:
        raise ValueError("invalid timestamp")
    return value

class ExecutionBridge:
    def __init__(self, path, session, start):
        self.replay = Replay(path, session, start)

    def execute(self, intent, quote, now):
        """Simulate an explicit worker buy/sell at the observed ask/bid.
        Never infer an order from an indicator, WAIT, or index observation.
        """
        now = timestamp(now)
        worker = intent["worker"]
        event_id = intent["id"]
        if worker not in WORKERS or not isinstance(event_id, str) or not event_id.strip():
            raise ValueError("invalid intent identity")
        action = intent["action"]
        if action == "wait":
            return False
        if action not in ("buy", "sell"):
            raise ValueError("invalid intent action")
        side = intent["side"]
        ticker = intent["ticker"]
        if side not in ("yes", "no") or not isinstance(ticker, str) or not ticker.strip():
            raise ValueError("invalid contract")
        if quote.get("ticker") != ticker or quote.get("exchange_timestamp_verified") is not True:
            raise ValueError("unverified or mismatched quote")
        issued = timestamp(intent["issued_at"])
        expires = timestamp(intent["expires_at"])
        qt = timestamp(quote["exchange_ts"])
        received = timestamp(quote["received_at"])
        if not issued <= qt <= received <= now < expires:
            raise ValueError("invalid chronology")
        if now - qt > 2:
            raise ValueError("stale quote")
        book = quote["quotes"][side]
        bid, ask = num(book["bid"]), num(book["ask"])
        if not 0 <= bid <= ask <= 1:
            raise ValueError("invalid book")
        price = ask if action == "buy" else bid
        liquidity = num(book["ask_size" if action == "buy" else "bid_size"])
        qty = num(intent["qty"])
        fee = num(intent["fee"])
        # Fee is an explicit hypothetical input, not an asserted exchange fee.
        fill = dict(ticker=ticker, side=side, action=action, qty=str(qty),
                    price=str(price), liquidity=str(liquidity), fee=str(fee),
                    now=now, opens=timestamp(quote["opens"]), closes=timestamp(quote["closes"]),
                    quote_time=qt)
        return self.replay.append(worker + ":" + event_id,
                                  dict(worker=worker,type="synthetic_fill",fill=fill))

    def report(self):
        return self.replay.performance()

    def close(self):
        self.replay.close()
