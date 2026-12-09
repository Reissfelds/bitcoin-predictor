"""Offline descriptive research: label recorded forecasts, not executable orders."""
from paper_replay_coordinator import WORKERS
from paper_execution_bridge import timestamp

def label(worker, row):
    if worker not in WORKERS or not isinstance(row,dict):
        raise ValueError("invalid observation")
    if row.get("source")!="recorded_replay":
        raise ValueError("recorded replay required")
    o=row["observation"]
    if not isinstance(o,dict):
        raise ValueError("invalid payload")
    kind=o.get("event")
    result=dict(worker=worker,kind=kind,label="WAIT",scope="unclassified",execution_enabled=False)
    p=o.get("predictions",{})
    if not isinstance(p,dict):
        return result
    if worker==WORKERS[1] and kind=="INDICATOR_DIRECTION_FORECAST":
        result.update(scope="reference_direction",label=p.get("agreement","WAIT"))
    elif worker==WORKERS[2] and kind=="FUSION_DIRECTION_FORECAST":
        result.update(scope="reference_direction",label=p.get("fusion","WAIT"))
    elif worker==WORKERS[2] and kind=="SHADOW_FORECAST":
        result.update(scope="contract_projection",label=p.get("fusion_confirmed_velocity","WAIT"))
    elif worker==WORKERS[3] and kind=="SHADOW_FORECAST":
        result.update(scope="contract_projection",label=p.get("velocity_all_trends_gate","WAIT"))
    elif worker==WORKERS[4]:
        result.update(scope="flow_observation",label="WAIT")
    if result["label"] not in ("UP","DOWN","WAIT"):
        result["label"]="WAIT"
    return result

def summarize(rows):
    counts={}
    for row in rows:
        x=label(row["worker"],row)
        k=(x["worker"],x["scope"],x["label"])
        counts[k]=counts.get(k,0)+1
    return [{"worker":w,"scope":s,"label":l,"count":n} for (w,s,l),n in sorted(counts.items())]
