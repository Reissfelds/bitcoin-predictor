"""Observation-only compatibility adapter; no orders or simulated fills."""
from paper_replay_coordinator import WORKERS
from paper_execution_bridge import timestamp

def classify(worker, observation, now):
    if worker not in WORKERS or not isinstance(observation,dict):
        raise ValueError("invalid observation")
    result=dict(worker=worker,event=observation.get("event","snapshot"),execution_enabled=False,status="unsupported_signal")
    if worker==WORKERS[0] and result["event"]=="ENTRY_EXIT_FORECAST":
        try:
            origin=timestamp(observation["origin"])
            horizon=timestamp(observation["horizon"])
            ticker=observation["ticker"]
            side=observation["side"]
            if not isinstance(ticker,str) or not ticker.startswith("KXBTC15M-") or side not in ("yes","no") or not 1<=horizon<=5:
                raise ValueError("invalid forecast")
            if not origin<=now<origin+horizon:
                result["status"]="expired_forecast"
            elif observation.get("signal")=="BUY_NOW_SHADOW":
                result.update(status="explicit_shadow_entry_observed",ticker=ticker,side=side,origin=origin,horizon=horizon)
            elif observation.get("signal")=="WAIT":
                result["status"]="worker_wait"
        except (ValueError,KeyError,TypeError):
            result["status"]="invalid_forecast"
    elif result["event"] in ("INDICATOR_DIRECTION_FORECAST","FUSION_DIRECTION_FORECAST","SHADOW_FORECAST"):
        result["status"]="forecast_only_no_explicit_action"
    elif worker==WORKERS[4]:
        result["status"]="flow_only_no_explicit_action"
    return result
