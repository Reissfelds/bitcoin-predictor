"""Read-only alignment of worker observations to archived exchange books."""
import json
import math
from paper_replay_coordinator import WORKERS

def align(db, worker, observation, received):
    if worker not in WORKERS or not isinstance(observation,dict):
        raise ValueError("invalid observation")
    event=observation.get("event","snapshot")
    out=dict(worker=worker,observation_event=event,execution_enabled=False,status="unsupported_observation")
    if event=="ENTRY_EXIT_FORECAST" and worker==WORKERS[0]:
        origin=observation.get("origin")
    elif event in ("INDICATOR_DIRECTION_FORECAST","FUSION_DIRECTION_FORECAST"):
        origin=observation.get("origin_ts")
    elif event=="SHADOW_FORECAST":
        raw=observation.get("source_ts_ms")
        origin=raw/1000 if isinstance(raw,(int,float)) and not isinstance(raw,bool) else None
    elif worker==WORKERS[4]:
        origin=observation.get("timestamp")
    elif event.endswith("_SCORE") or event in ("ENTRY_EXIT_BOOK","TREND_V8_INPUT","TREND_INPUT_ERROR"):
        return dict(out,status="diagnostic_only")
    else:
        return out
    if isinstance(origin,bool) or not isinstance(origin,(int,float)) or not math.isfinite(origin) or origin<0:
        return dict(out,status="invalid_origin")
    # Normalize diagnostics only, using a recent bounded four-timestamp probe.
    # Preserve original origin and require the entire uncertainty interval
    # to precede receipt. Do not treat this as exchange clock verification.
    if worker==WORKERS[0] and event=="ENTRY_EXIT_FORECAST":
        probe=observation.get("clock_probe")
        if probe is not None:
            fields=("offset_ns","uncertainty_ns","age_ms")
            if not isinstance(probe,dict) or any(type(probe.get(k)) is not int for k in fields):
                return dict(out,status="invalid_clock_probe")
            offset,uncertainty,age=(probe[k] for k in fields)
            if not 0<=age<=15000 or not 0<=uncertainty<=10_000_000 or abs(offset)>50_000_000:
                return dict(out,status="clock_probe_rejected",original_origin=origin)
            adjusted=origin+offset/1e9
            out.update(original_origin=origin,normalized_origin=adjusted,clock_offset_ms=offset/1e6,
                       clock_uncertainty_ms=uncertainty/1e6,clock_probe_age_ms=age)
            if adjusted+uncertainty/1e9>received:
                return dict(out,status="clock_chronology_uncertain")
            origin=adjusted
    if origin>received:
        return dict(out,status="future_origin",clock_lead_ms=round((origin-received)*1000),origin=origin,received=received)
    out["arrival_delay_ms"]=round((received-origin)*1000)
    ticker=observation.get("ticker")
    # Never associate a different explicit contract, or use a quote that
    # was captured after the observation arrived.
    sql="SELECT ticker,sequence,exchange_ms,captured_ms FROM market_book_history WHERE exchange_ms<=? AND exchange_ms>=? AND captured_ms<=?"
    args=[int(received*1000),int(received*1000)-2000,int(received*1000)]
    if ticker:
        sql+=" AND ticker=?"
        args.append(ticker)
    row=db.execute(sql+" ORDER BY exchange_ms DESC,captured_ms DESC LIMIT 1",args).fetchone()
    if row is None:
        return dict(out,status="no_fresh_archived_quote")
    t,seq,exchange,captured=row
    return dict(out,status="aligned_explicit_contract" if ticker else "aligned_market_context_only",
                ticker=t,sequence=seq,exchange_ms=exchange,captured_ms=captured,
                quote_age_ms=round(received*1000-exchange))
