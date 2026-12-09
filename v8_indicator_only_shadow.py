"""Isolated MACD/RSI14 experiment. No orders, no order-flow inputs."""
import asyncio
import os
import time
import kalshi_feed_probe as feed
from paper_worker_publisher import Publisher
from v8_trend_fusion_shadow import (
    HORIZONS, FORECAST_STEP_S, state, candle_loop, direction, vote,
    pending, score_pending
)
from v8_trend_fusion_shadow import emit as fusion_emit

VERSION="v8-indicator-only-v1"
last_slot=None
last_sec=None
last_source=None

def emit(event, **fields):
    feed.emit({"event":event,"experiment":VERSION,**fields})

def indicator_predictions(m, indicators):
    v=indicators[m]
    macd=direction(v["histogram"])
    rsi=direction(v["rsi14"]-50,5)
    # Same technical-only rule as fusion, enabling a matched ablation comparison.
    near=[vote(indicators[k]) for k in HORIZONS if abs(k-m)<=2]
    technical=vote(v)+sum(near)/len(near)
    return {"macd_only":macd,"rsi14_only":rsi,
        "macd_rsi":direction(technical,1),
        "agreement":macd if macd==rsi else "WAIT"}

def checkpoint(row,ticks):
    global last_slot,last_sec,last_source
    source=row["source_ts_ms"]
    if not -50<=row["decision_age_ms"]<=250 or (last_source is not None and source<=last_source):
        return
    last_source=source
    now=source/1000
    sec=int(now)
    price=float(row["price_usd"])
    if sec!=last_sec:
        score_pending(sec,price)
        last_sec=sec
    ind=state["indicators"]
    if len(ind)!=15 or not 0<=now-state["boundary"]<=90:
        return
    slot=sec//FORECAST_STEP_S
    if slot==last_slot:
        return
    last_slot=slot
    for m in HORIZONS:
        preds=indicator_predictions(m,ind)
        stamp=time.time_ns()//1000000
        if not 0<=stamp-source<=250:
            continue
        rec={"origin_ts":sec,"due_ts":sec+60*m,"horizon_min":m,
            "reference_usd":price,"predictions":preds,"samples":0,"above":0,"below":0}
        pending[(sec,m)]=rec
        emit("INDICATOR_DIRECTION_FORECAST",origin_ts=sec,due_ts=rec["due_ts"],
            horizon_min=m,recorded_ts_ms=stamp,source_ts_ms=source,
            reference_usd=price,predictions=preds,indicator=ind[m],
            candle_boundary=state["boundary"])

async def main():
    feed.emit=Publisher("v8-indicator-only-shadow").wrap(feed.emit)
    if os.getenv("LIVE_TRADING","false").strip().lower() not in ("false","0","no"):
        raise RuntimeError("Shadow-only worker refuses LIVE_TRADING")
    original_emit=feed.emit
    def filtered_emit(row):
        event=row.get("event","")
        if event=="BRTI_PRICE":
            return
        row=dict(row)
        if event.startswith("FUSION_"):
            row["event"]="INDICATOR_"+event[len("FUSION_"):]
            row["experiment"]=VERSION
        original_emit(row)
    feed.emit=filtered_emit
    feed.shadow_checkpoint=checkpoint
    feed.graph_shadow=lambda row:None
    asyncio.create_task(candle_loop())
    await feed.run()

if __name__=="__main__":
    asyncio.run(main())
