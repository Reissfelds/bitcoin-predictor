"""Read-only prospective contract repricing research. No order endpoints."""
import asyncio, time, os, json, math
from collections import deque
from decimal import Decimal, ROUND_CEILING
from urllib.request import urlopen, Request
from urllib.error import HTTPError
import kalshi_feed_probe as feed
from paper_worker_publisher import Publisher

VERSION="entry-exit-shadow-v1"
HORIZONS=(1,2,3,4,5)
BUDGET=Decimal("5")
LATENCY=.5
latest={}
history=deque(maxlen=1800)
pending=[]
last_slot=-1

def emit(event,**fields):
    feed.emit({"event":event,"experiment":VERSION,**fields})

def fee(q,p):
    # Conservative whole-cent rounding, standard taker fee assumption.
    q,p=Decimal(str(q)),Decimal(str(p))
    return (Decimal(".07")*q*p*(1-p)).quantize(Decimal(".01"),rounding=ROUND_CEILING)

def parse_book(data):
    book=data["orderbook_fp"]
    out={}
    for side in ("yes","no"):
        levels=[(float(p),float(q)) for p,q in book[side+"_dollars"]]
        if any(not math.isfinite(p) or not math.isfinite(q) or not 0<p<1 or q<=0 for p,q in levels):
            raise ValueError("invalid book")
        out[side]=sorted(levels,reverse=True)
    return out

def quotes(book):
    result={}
    for side,other in (("yes","no"),("no","yes")):
        b=book[side][0] if book[side] else (None,0)
        a=book[other][0] if book[other] else (None,0)
        result[side]={"bid":b[0],"bid_size":b[1],"ask":None if a[0] is None else round(1-a[0],4),"ask_size":a[1]}
    if any(v["bid"] is not None and v["ask"] is not None and v["bid"]>v["ask"] for v in result.values()):
        raise ValueError("crossed book")
    return result

def get_book(ticker):
    start=time.time()
    url="https://external-api.kalshi.com/trade-api/v2/markets/"+ticker+"/orderbook"
    with urlopen(Request(url,headers={"User-Agent":"Reissfelds-private-research"}),timeout=3) as response:
        data=json.load(response)
    end=time.time()
    return start,end,quotes(parse_book(data))

def checkpoint(row,ticks):
    if "ticker" not in row or not -50<=row["decision_age_ms"]<=250:
        return
    t=row["source_ts_ms"]/1000
    recent=sorted({int(round(ts*1000)):float(p) for ts,p in ticks if t-60<ts<=t}.items())
    if len(recent)!=300 or any(b[0]-a[0]!=200 for a,b in zip(recent,recent[1:])):
        return
    vals=[p for _,p in recent]
    raw=float(row["price_usd"])
    avg=sum(vals)/300
    projected={h:(sum(vals[h*5:])+raw*h*5)/300 for h in HORIZONS}
    latest.update(ticker=row["ticker"],source_ts=t,raw=raw,avg=avg,target=float(row["target_usd"]),
                  close=row["close_ts"],projected=projected)

def size_for(ask,depth):
    p=Decimal(str(ask))
    n=min(int(depth),int(BUDGET/p))
    while n>0 and n*p+fee(n,p)>BUDGET:
        n-=1
    return n

def bucket(seconds):
    return "0-30s" if seconds<=30 else "30-60s" if seconds<=60 else "1-5m" if seconds<=300 else "5-10m" if seconds<=600 else "10-15m"

def estimate_slope(ticker,side,now):
    # Fit only observations already available at decision time.
    rows=[r for r in history if r["ticker"]==ticker and now-120<=r["at"]<now and r["q"][side]["bid"] is not None]
    if len(rows)<30:
        return None
    x=[r["avg"] for r in rows]
    y=[r["q"][side]["bid"] for r in rows]
    mx=sum(x)/len(x);my=sum(y)/len(y)
    den=sum((v-mx)**2 for v in x)
    if den<1:
        return None
    return sum((a-mx)*(b-my) for a,b in zip(x,y))/den

def score(record,snapshot):
    now=snapshot["at"]
    if record["ticker"]!=snapshot["ticker"]:
        return
    q=snapshot["q"][record["side"]]
    if record["entry"] is None and now>=record["at"]+LATENCY:
        if now>record["at"]+LATENCY+1 or q["ask"] is None:
            record["entry"]="missing"
        else:
            n=size_for(q["ask"],q["ask_size"])
            record["entry"]=(n,q["ask"]) if n else "missing"
    if now<record["at"]+record["h"]:
        return False
    if now>record["at"]+record["h"]+1 or q["bid"] is None:
        emit("ENTRY_EXIT_MISSING",ticker=record["ticker"],side=record["side"],horizon=record["h"],origin=record["at"])
        return True
    entry=record["entry"]
    pnl=None
    if isinstance(entry,tuple) and q["bid_size"]>=entry[0]:
        n,p=entry
        p,b=Decimal(str(p)),Decimal(str(q["bid"]))
        pnl=float(n*(b-p)-fee(n,p)-fee(n,b))
    emit("ENTRY_EXIT_SCORE",ticker=record["ticker"],side=record["side"],horizon=record["h"],origin=record["at"],
         observed_at=now,bucket=record["bucket"],signal=record["signal"],predicted_bid=record["predicted_bid"],
         initial_bid=record["bid"],actual_bid=q["bid"],raw_move=snapshot["raw"]-record["raw"],
         avg_move=snapshot["avg"]-record["avg"],simulated_pnl=pnl,
         predicted_bid_error=abs(q["bid"]-record["predicted_bid"]) if record["predicted_bid"] is not None else None,
         persistence_error=abs(q["bid"]-record["bid"]) if record["bid"] is not None else None,
         simulated_entry=entry,exit_bid_size=q["bid_size"])
    return True

async def book_loop():
    global last_slot
    while True:
        data=dict(latest)
        if not data or time.time()-data["source_ts"]>1 or time.time()>=data["close"]:
            await asyncio.sleep(.25)
            continue
        try:
            start,end,q=await asyncio.to_thread(get_book,data["ticker"])
            d=dict(latest)
            if d.get("ticker")!=data["ticker"] or end-d.get("source_ts",0)>1 or end-d["source_ts"]<-.25 or end-start>.8 or end>=d["close"]:
                await asyncio.sleep(.5)
                continue
            snap={**d,"at":end,"q":q}
            remaining=d["close"]-end
            emit("ENTRY_EXIT_BOOK",ticker=d["ticker"],at=end,request_ms=round((end-start)*1000),
                 source_ts=d["source_ts"],raw=d["raw"],average=d["avg"],target=d["target"],
                 remaining=remaining,bucket=bucket(remaining),quotes=q)
            for r in pending[:]:
                if r["ticker"]!=d["ticker"] or end>r["at"]+r["h"]+2:
                    emit("ENTRY_EXIT_MISSING",ticker=r["ticker"],side=r["side"],horizon=r["h"],origin=r["at"])
                    pending.remove(r)
                elif score(r,snap):
                    pending.remove(r)
            slot=int(end)
            if slot!=last_slot and remaining>7:
                last_slot=slot
                for side in ("yes","no"):
                    v=q[side]
                    if v["bid"] is None or v["ask"] is None:
                        continue
                    slope=estimate_slope(d["ticker"],side,end)
                    n=size_for(v["ask"],v["ask_size"])
                    for h in HORIZONS:
                        pred=None if slope is None else max(0,min(1,v["bid"]+slope*(d["projected"][h]-d["avg"])))
                        estimated=None if pred is None or not n else float(n*(Decimal(str(pred))-Decimal(str(v["ask"])))-fee(n,v["ask"])-fee(n,pred))
                        signal="BUY_NOW_SHADOW" if estimated is not None and estimated>.05 else "WAIT"
                        r={"ticker":d["ticker"],"side":side,"at":end,"h":h,"bucket":bucket(remaining),
                           "raw":d["raw"],"avg":d["avg"],"bid":v["bid"],"entry":None,"signal":signal,"predicted_bid":pred}
                        pending.append(r)
                        emit("ENTRY_EXIT_FORECAST",ticker=r["ticker"],side=side,origin=end,horizon=h,
                             predicted_bid=pred,initial_bid=v["bid"],ask=v["ask"],slope=slope,
                             signal=signal,estimated_net=estimated,
                             exit_policy="fixed_horizon_shadow",estimated_contracts=n)
            history.append(snap)
        except HTTPError as e:
            emit("ENTRY_EXIT_BOOK_HTTP_ERROR",status=e.code)
            await asyncio.sleep(15 if e.code==429 else 5)
        except Exception as e:
            emit("ENTRY_EXIT_BOOK_ERROR",kind=type(e).__name__,detail=str(e)[:120])
            await asyncio.sleep(3)
        await asyncio.sleep(.5)

async def main():
    feed.emit=Publisher("kalshi-entry-exit-shadow").wrap(feed.emit)
    if os.getenv("LIVE_TRADING","false").lower()!="false":
        raise RuntimeError("shadow only")
    original=feed.emit
    feed.emit=lambda row: original(row) if row.get("event")!="BRTI_PRICE" else None
    feed.shadow_checkpoint=checkpoint
    feed.graph_shadow=lambda row:None
    asyncio.create_task(book_loop())
    await feed.run()

if __name__=="__main__":
    asyncio.run(main())
