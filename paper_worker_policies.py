"""Experimental paper-only policy interface. No exchange order submission.
Each worker must supply an explicit action for its own contract. Generic price
direction and order flow are not treated as calibrated contract forecasts.
"""
from paper_replay_coordinator import WORKERS
from paper_execution_bridge import timestamp

def proposed_action(worker, observation, ticker, now):
    if worker not in WORKERS:
        raise ValueError("unknown worker")
    wait={"worker":worker,"action":"wait"}
    if not isinstance(observation,dict) or not isinstance(ticker,str):
        return wait
    try:
        now=timestamp(now)
        if worker==WORKERS[0] and observation.get("event")=="ENTRY_EXIT_FORECAST":
            if observation.get("signal")!="BUY_NOW_SHADOW":
                return wait
            issued=timestamp(observation["origin"])
            horizon=timestamp(observation["horizon"])
            if not 1<=horizon<=5:
                return wait
            expires=issued+horizon
            action="buy"
            ident=f"entry:{ticker}:{observation.get('side')}:{issued}:{horizon}"
        elif observation.get("event")=="PAPER_EXPLICIT_ACTION" and observation.get("worker")==worker:
            issued=timestamp(observation["issued_at"])
            expires=timestamp(observation["expires_at"])
            action=observation.get("action")
            ident=observation.get("id")
        else:
            return wait
        side=observation.get("side")
        if observation.get("ticker")!=ticker or not ticker.startswith("KXBTC15M-") or side not in ("yes","no") or action not in ("buy","sell") or not issued<=now<expires or not isinstance(ident,str) or not ident:
            return wait
        return dict(worker=worker,source="paper_experiment",id=ident,action=action,ticker=ticker,side=side,issued_at=issued,expires_at=expires)
    except (ValueError,TypeError,KeyError,ArithmeticError):
        return wait
