"""Validate explicit hypothetical instructions for offline replay only."""
from paper_replay_coordinator import WORKERS
from paper_execution_bridge import num, timestamp

def adapt(worker, message):
    if worker not in WORKERS or not isinstance(message, dict):
        raise ValueError("invalid worker or instruction")
    if message.get("source") not in ("recorded_replay", "synthetic_fixture"):
        raise ValueError("offline replay provenance required")
    if message.get("worker") != worker:
        raise ValueError("worker mismatch")
    action = message.get("action")
    if action not in ("buy", "sell", "wait"):
        raise ValueError("explicit action required")
    ident = message.get("id")
    if not isinstance(ident, str) or not ident.strip():
        raise ValueError("instruction identity required")
    result = dict(worker=worker, id=ident, action=action)
    if action == "wait":
        return result
    ticker, side = message.get("ticker"), message.get("side")
    if not isinstance(ticker, str) or not ticker.strip() or side not in ("yes", "no"):
        raise ValueError("invalid contract")
    qty, fee = num(message["qty"]), num(message["fee"])
    issued, expires = timestamp(message["issued_at"]), timestamp(message["expires_at"])
    if qty <= 0 or fee < 0 or issued >= expires:
        raise ValueError("invalid instruction bounds")
    return dict(result, ticker=ticker, side=side, qty=str(qty), fee=str(fee),
                issued_at=issued, expires_at=expires)
