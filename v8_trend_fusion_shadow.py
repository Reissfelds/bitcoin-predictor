"""Prospective 1–15 minute trend experiment. Research only; never places orders."""
import asyncio
import json
import math
import os
import time
from collections import deque
from datetime import datetime, timezone
from urllib.request import Request, urlopen

from websockets.asyncio.client import connect
import kalshi_feed_probe as feed
from paper_worker_publisher import Publisher

VERSION = "v8-trend-fusion-v1"
HORIZONS = (1, 5)
last_diagnostic_slot = None
LARGE_FILL_USD = 100_000
FORECAST_STEP_S = 15
CANDLE_HISTORY = 1200
CANDLE_URL = "https://api.exchange.coinbase.com/products/BTC-USD/candles"
COINBASE_WS = "wss://ws-feed.exchange.coinbase.com"
state = {"indicators": {}, "boundary": 0, "flow_start": 0, "flow_last": 0}
trades = deque()
pending = {}
last_forecast_slot = None
last_sample_s = None
last_seen_source_ms = None

def emit(event, **fields):
    feed.emit({"event": event, "experiment": VERSION, **fields})

def direction(value, threshold=0):
    return "UP" if value > threshold else "DOWN" if value < -threshold else "WAIT"

def ema(values, period):
    if len(values) < period:
        raise ValueError("short EMA history")
    out = [sum(values[:period])/period]
    a = 2/(period+1)
    for v in values[period:]:
        out.append(a*v + (1-a)*out[-1])
    return out

def rsi14(values):
    if len(values) < 15:
        raise ValueError("short RSI history")
    changes = [b-a for a,b in zip(values, values[1:])]
    up = sum(max(x,0) for x in changes[:14])/14
    down = sum(max(-x,0) for x in changes[:14])/14
    for x in changes[14:]:
        up = (13*up + max(x,0))/14
        down = (13*down + max(-x,0))/14
    return 50.0 if up == down == 0 else 100.0 if down == 0 else 100-100/(1+up/down)

def completed_closes(candles, minutes, boundary):
    step = minutes*60
    end = boundary//step*step
    # Never use an incomplete higher-timeframe candle.
    closes = []
    for start in range(end-70*step, end, step):
        if any(t not in candles for t in range(start,start+step,60)):
            continue
        closes.append((start,candles[start+step-60][3]))
    # Do not bridge missing candle groups or use stale closes.
    if len(closes) < 50 or closes[-1][0] != end-step:
        raise ValueError("insufficient consecutive completed candles")
    contiguous = [closes[-1]]
    for bar in reversed(closes[:-1]):
        if contiguous[-1][0]-bar[0] != step:
            break
        contiguous.append(bar)
    if len(contiguous) < 50:
        raise ValueError("insufficient contiguous completed candles")
    return [x[1] for x in reversed(contiguous)]

def indicator(values):
    fast,slow = ema(values,12),ema(values,26)
    macd = [a-b for a,b in zip(fast[-len(slow):],slow)]
    signal = ema(macd,9)
    hist = macd[-1]-signal[-1]
    return {"macd":macd[-1],"signal":signal[-1],"histogram":hist,
            "histogram_bps":hist/values[-1]*10000,"rsi14":rsi14(values),
            "return_bps":(values[-1]/values[-2]-1)*10000}

def indicators_for(candles,boundary):
    return {m:indicator(completed_closes(candles,m,boundary)) for m in HORIZONS}

def fetch_chunk(start,end):
    from urllib.parse import urlencode
    query = urlencode({"granularity":60,
        "start":datetime.fromtimestamp(start,timezone.utc).isoformat(),
        "end":datetime.fromtimestamp(end,timezone.utc).isoformat()})
    req = Request(CANDLE_URL+"?"+query,headers={"User-Agent":"Reissfelds-shadow-research"})
    with urlopen(req,timeout=15) as response:
        rows=json.load(response)
    if not isinstance(rows,list):
        raise ValueError("invalid candle response")
    data={}
    for row in rows:
        if not isinstance(row,list) or len(row)!=6:
            continue
        t=int(row[0]); vals=tuple(float(v) for v in row[1:])
        if start<=t<end and t%60==0 and all(math.isfinite(v) for v in vals) and min(vals[:4])>0:
            data[t]=vals
    return data

def refresh_candles(cache,boundary):
    first=boundary-CANDLE_HISTORY*60
    missing=[t for t in range(first,boundary,60) if t not in cache]
    if missing:
        # Only fetch missing ranges; one historical warmup, then closed live candles.
        start=missing[0]
        while start<boundary:
            end=min(start+270*60,boundary)
            if any(t not in cache for t in range(start,end,60)):
                cache.update(fetch_chunk(start,end))
                time.sleep(.35)
            start=end
    for t in list(cache):
        if t<first or t>=boundary:
            del cache[t]
    return indicators_for(cache,boundary)

async def candle_loop():
    cache={}
    while True:
        boundary=int(time.time())//60*60
        if boundary!=state["boundary"]:
            try:
                values=await asyncio.to_thread(refresh_candles,cache,boundary)
                state["indicators"]=values
                state["boundary"]=boundary
                emit("FUSION_INDICATORS_READY",boundary=boundary,intervals=len(values),
                     indicators=values,history="closed_coinbase_candles")
            except Exception as e:
                emit("FUSION_CANDLE_ERROR",kind=type(e).__name__,detail=str(e)[:150])
        await asyncio.sleep(5)

async def flow_loop():
    while True:
        try:
            async with connect(COINBASE_WS,open_timeout=15) as ws:
                trades.clear()
                state["flow_start"]=time.time()
                state["flow_last"]=0
                last_id=-1
                await ws.send(json.dumps({"type":"subscribe","product_ids":["BTC-USD"],"channels":["matches","heartbeat"]}))
                emit("FUSION_FLOW_CONNECTED",source="coinbase_exchange_matches")
                while True:
                    msg=json.loads(await asyncio.wait_for(ws.recv(),timeout=30))
                    if msg.get("type")!="match" or msg.get("product_id")!="BTC-USD":
                        continue
                    try:
                        ts=datetime.fromisoformat(msg["time"].replace("Z","+00:00")).timestamp()
                        usd=float(msg["price"])*float(msg["size"])
                        tid=int(msg["trade_id"])
                        side=msg["side"]
                        if not math.isfinite(usd) or usd<=0 or side not in ("buy","sell") or not -1<=time.time()-ts<=10:
                            continue
                        if tid<=last_id:
                            continue
                        # Coinbase match.side is the maker side, so reverse to obtain aggressor side.
                        last_id=tid
                        trades.append((ts,usd,1 if side=="sell" else -1))
                        state["flow_last"]=ts
                        while trades and trades[0][0]<time.time()-300:
                            trades.popleft()
                    except (KeyError,ValueError,TypeError):
                        continue
        except Exception as e:
            state["flow_last"]=0
            emit("FUSION_FLOW_ERROR",kind=type(e).__name__)
            await asyncio.sleep(5)

def flow_snapshot(now):
    if now-state["flow_start"]<60 or not 0<=now-state["flow_last"]<=10:
        return None
    result={}
    for w in (60,300):
        if now-state["flow_start"]<w:
            continue
        items=[(usd,side) for t,usd,side in trades if now-w<=t<=now]
        buy=sum(usd for usd,side in items if side==1)
        sell=sum(usd for usd,side in items if side==-1)
        total=buy+sell
        result[w]={"buy_usd":buy,"sell_usd":sell,"imbalance":(buy-sell)/total if total else 0,
            "large_buy_fill_usd":sum(usd for usd,side in items if side==1 and usd>=LARGE_FILL_USD),
            "large_sell_fill_usd":sum(usd for usd,side in items if side==-1 and usd>=LARGE_FILL_USD),
            "fills":len(items)}
    return result if 60 in result else None

def vote(ind):
    # Fixed, uncalibrated rule. RSI confirms momentum rather than acting as a reversal oracle.
    return (1 if ind["histogram"]>0 else -1 if ind["histogram"]<0 else 0) + (1 if ind["rsi14"]>=55 else -1 if ind["rsi14"]<=45 else 0)

def predictions_for(m,indicators,flow,velocity):
    local=vote(indicators[m])
    near=[vote(indicators[k]) for k in HORIZONS]
    context=sum(near)/len(near)
    technical=local + context
    flow_vote=0
    if flow:
        w=flow.get(300,flow[60])
        flow_vote=max(-1,min(1,w["imbalance"]*2))
        large=w["large_buy_fill_usd"]-w["large_sell_fill_usd"]
        denom=w["large_buy_fill_usd"]+w["large_sell_fill_usd"]
        if denom:
            flow_vote+=max(-1,min(1,large/denom))
    vel_vote=1 if velocity>0 else -1 if velocity<0 else 0
    combined=technical+flow_vote+vel_vote
    return {"momentum_baseline":direction(velocity),"macd_rsi":direction(technical,1),
        "fusion":direction(combined,2) if flow else "WAIT"},combined

def score_pending(now_s,price):
    for key,rec in list(pending.items()):
        due=rec["due_ts"]
        if now_s<due:
            if now_s>rec["origin_ts"]:
                rec["samples"]+=1
                rec["above"]+=price>rec["reference_usd"]
                rec["below"]+=price<rec["reference_usd"]
            continue
        del pending[key]
        if now_s>due+2:
            emit("FUSION_DIRECTION_MISSING",origin_ts=rec["origin_ts"],horizon_min=rec["horizon_min"],due_ts=due)
            continue
        actual=direction(price-rec["reference_usd"])
        coverage=rec["samples"]/max(1,rec["horizon_min"]*60-1)
        emit("FUSION_DIRECTION_SCORE",origin_ts=rec["origin_ts"],due_ts=due,horizon_min=rec["horizon_min"],
            reference_usd=rec["reference_usd"],actual_usd=price,actual_direction=actual,
            move_usd=price-rec["reference_usd"],predictions=rec["predictions"],
            correct={k:None if p=="WAIT" or actual=="WAIT" else p==actual for k,p in rec["predictions"].items()},
            path_coverage=min(1,coverage),fraction_above=rec["above"]/rec["samples"] if rec["samples"] else None,
            fraction_below=rec["below"]/rec["samples"] if rec["samples"] else None)

def checkpoint(row,ticks):
    global last_forecast_slot,last_sample_s,last_seen_source_ms,last_diagnostic_slot
    source=row["source_ts_ms"]
    def diagnostic(reason):
        global last_diagnostic_slot
        slot=int(time.time())//15
        if slot!=last_diagnostic_slot:
            last_diagnostic_slot=slot
            emit("FUSION_INPUT_DIAGNOSTIC",reason=reason,source_ts_ms=source,decision_age_ms=row["decision_age_ms"],lag_ms=row.get("lag_ms"),price_usd=row.get("price_usd"))
    if not -50<=row["decision_age_ms"]<=250:
        diagnostic("decision_age")
        return
    if last_seen_source_ms is not None and source<=last_seen_source_ms:
        diagnostic("duplicate_or_out_of_order")
        return
    last_seen_source_ms=source
    now=source/1000
    sec=int(now)
    price=float(row["price_usd"])
    if sec!=last_sample_s:
        score_pending(sec,price)
        last_sample_s=sec
    ind=state["indicators"]
    if set(ind)!=set(HORIZONS) or not 0<=now-state["boundary"]<=90:
        diagnostic("indicators_not_ready_or_stale")
        return
    recent=[(t,float(p)) for t,p in ticks if now-60<=t<=now]
    if not recent or now-recent[0][0]<55:
        diagnostic("price_history_warmup")
        return
    diagnostic("ready")
    velocity=(price-recent[0][1])/max(1,now-recent[0][0])
    flow=flow_snapshot(now)
    slot=sec//FORECAST_STEP_S
    if slot!=last_forecast_slot:
        last_forecast_slot=slot
        if not flow:
            emit("FUSION_WAIT",reason="order_flow_not_warm_or_stale",source_ts_ms=source)
        for m in HORIZONS:
            preds,value=predictions_for(m,ind,flow,velocity)
            rec={"origin_ts":sec,"due_ts":sec+60*m,"horizon_min":m,"reference_usd":price,
                 "predictions":preds,"samples":0,"above":0,"below":0}
            pending[(sec,m)]=rec
            emit("FUSION_DIRECTION_FORECAST",origin_ts=sec,due_ts=rec["due_ts"],horizon_min=m,
                recorded_ts_ms=time.time_ns()//1000000,source_ts_ms=source,reference_usd=price,
                predictions=preds,rule_score=value,indicator=ind[m],flow=flow,velocity_usd_s=velocity)
    if "ticker" not in row:
        return
    remain=row["close_ts"]-now
    m=next((m for m in HORIZONS if 60*m-1<=remain<=60*m),None)
    if m is None:
        return
    k=(row["ticker"],m*60)
    if k in feed.forecasts:
        return
    a=row.get("velocity_analysis",{})
    if not a.get("ready"):
        return
    baseline="UP" if price>=float(row["target_usd"]) else "DOWN"
    projected=a["projection_direction"]
    preds,_=predictions_for(m,ind,flow,velocity)
    fused=preds["fusion"]
    stamp=time.time_ns()//1000000
    if stamp>=row["close_ts"]*1000 or stamp-source>250:
        return
    record={"event":"SHADOW_FORECAST","experiment":VERSION,"ticker":row["ticker"],"horizon":m*60,
        "recorded_ts_ms":stamp,"source_ts_ms":source,"close_ts":row["close_ts"],"target_usd":row["target_usd"],
        "reference_usd":price,"predictions":{"target_persistence":baseline,"velocity":projected,
        "fusion_confirmed_velocity":projected if fused==projected else "WAIT"}}
    feed.forecasts[k]=record
    feed.emit(record)

async def main():
    feed.emit=Publisher("v8-trend-fusion-shadow").wrap(feed.emit)
    if os.getenv("LIVE_TRADING","false").strip().lower() not in ("false","0","no"):
        raise RuntimeError("Shadow-only worker refuses LIVE_TRADING")
    original_emit=feed.emit
    def filtered_emit(row):
        if row.get("event")!="BRTI_PRICE":
            original_emit(row)
    feed.emit=filtered_emit
    feed.shadow_checkpoint=checkpoint
    feed.graph_shadow=lambda row:None
    asyncio.create_task(candle_loop())
    asyncio.create_task(flow_loop())
    await feed.run()

if __name__=="__main__":
    asyncio.run(main())
