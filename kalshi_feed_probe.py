import asyncio, base64, json, os, time
from cryptography.hazmat.primitives.serialization import load_pem_private_key, load_ssh_private_key, load_der_private_key
from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PrivateKey
from websockets.asyncio.client import connect

URL="wss://external-api-ws.kalshi.com/trade-api/ws/v2"
PATH="/trade-api/ws/v2"
# Default remains unchanged for other callers; trend shadow sets its own bounded budget.
DECISION_MAX_AGE_MS=250

from decimal import Decimal
from datetime import datetime
from urllib.request import urlopen
from urllib.error import HTTPError
from collections import deque
from queue import Queue, Full
from threading import Thread

# Keep stdout backpressure off the WebSocket receive path.
log_queue=Queue(maxsize=4096)
dropped_logs=0
def log_writer():
    while True:
        row=log_queue.get()
        print(json.dumps(row,separators=(',',':')),flush=True)

def emit(row):
    global dropped_logs
    try:
        log_queue.put_nowait(row)
    except Full:
        dropped_logs+=1

from kalshi_target_velocity import analyze

# Prospective shadow tests only; no orders or trading credentials used here.
CHECKPOINTS=(600,300,180,60,30,15,5)
forecasts={}
scored=set()
def shadow_checkpoint(row,ticks):
    if 'ticker' not in row or not -50<=row['decision_age_ms']<=DECISION_MAX_AGE_MS:
        return
    remaining=row['close_ts']-row['decision_ts_ms']/1000
    horizon=next((h for h in CHECKPOINTS if h-1<=remaining<=h),None)
    if horizon is None:
        return
    k=(row['ticker'],horizon)
    if k in forecasts:
        return
    end=row['source_ts_ms']/1000
    recent=sorted({t:Decimal(p) for t,p in ticks if end-60<t<=end}.items())
    if len(recent)<298 or recent[-1][0]-recent[0][0]<59.4 or any(b[0]-a[0]>.25 for a,b in zip(recent,recent[1:])):
        return
    avg=sum(p for t,p in recent)/len(recent)
    target=Decimal(row['target_usd'])
    direction=lambda p: 'UP' if p>=target else 'DOWN'
    predictions={'raw_persistence':direction(Decimal(row['price_usd'])),'average_persistence':direction(avg)}
    analysis=row.get('velocity_analysis',{})
    predictions['velocity']=analysis['projection_direction'] if analysis.get('ready') and analysis.get('signal')=='PROJECTION_ONLY' else 'WAIT'
    # Hold current raw price constant for future samples in final settlement minute.
    start=row['close_ts']-60
    observed=[p for t,p in recent if start<=t<row['close_ts']]
    if remaining>=60:
        projection=Decimal(row['price_usd'])
    else:
        projection=(sum(observed)+Decimal(row['price_usd'])*max(0,300-len(observed)))/300
    predictions['settlement_hold']=direction(projection)
    stamp=time.time_ns()//1000000
    if stamp>=row['close_ts']*1000 or stamp-row['source_ts_ms']>DECISION_MAX_AGE_MS:
        return
    record={'event':'SHADOW_FORECAST','ticker':row['ticker'],'horizon':horizon,'source_ts_ms':row['source_ts_ms'],'recorded_ts_ms':stamp,'close_ts':row['close_ts'],'target_usd':row['target_usd'],'raw_usd':row['price_usd'],'avg60_usd':str(avg),'projected_hold_usd':str(projection),'predictions':predictions}
    forecasts[k]=record
    emit(record)

def settled_market(ticker):
    with urlopen('https://external-api.kalshi.com/trade-api/v2/markets/'+ticker,timeout=5) as response:
        return json.load(response).get('market',{})

async def score_shadow():
    while True:
        await asyncio.sleep(30)
        for ticker in sorted({k[0] for k,v in forecasts.items() if v['close_ts']<time.time() and k[0] not in scored}):
            try:
                m=await asyncio.to_thread(settled_market,ticker)
                if m.get('ticker')!=ticker or m.get('status') not in ('finalized','settled') or m.get('result') not in ('yes','no'):
                    continue
                actual='UP' if m['result']=='yes' else 'DOWN'
                for k,v in list(forecasts.items()):
                    if k[0]==ticker:
                        emit({'event':'SHADOW_SCORE','ticker':ticker,'horizon':k[1],'recorded_ts_ms':v['recorded_ts_ms'],'actual':actual,'predictions':v['predictions'],'correct':{name:(None if pred=='WAIT' else pred==actual) for name,pred in v['predictions'].items()}})
                        del forecasts[k]
                scored.add(ticker)
            except HTTPError as e:
                emit({'event':'SHADOW_SETTLEMENT_HTTP_ERROR','status':e.code})
                if e.code==429:
                    await asyncio.sleep(60)
                    break
            except Exception as e:
                emit({'event':'SHADOW_SETTLEMENT_ERROR','kind':type(e).__name__})



# Independent prospective graph proxy test. No app observations are available here.
# Exact 200ms grid; missing samples invalidate the window instead of interpolation.
graph_prices={}
graph_pending={}
graph_last_ms=None
def graph_shadow(row):
    global graph_last_ms
    t=row['source_ts_ms']
    if not -50<=row['decision_age_ms']<=DECISION_MAX_AGE_MS or t%200:
        return
    if graph_last_ms is not None and t<=graph_last_ms:
        return
    graph_last_ms=t
    p=Decimal(row['price_usd'])
    graph_prices[t]=p
    for old in list(graph_prices):
        if old<t-65000:
            del graph_prices[old]
    def window(end):
        return [graph_prices.get(s) for s in range(end-59800,end+1,200)]
    values=window(t)
    if any(v is None for v in values):
        return
    avg=sum(values)/300
    # Compare raw persistence, average persistence, and known-window turnover.
    for key in list(graph_pending):
        due,origin=key
        if due>t:
            continue
        record=graph_pending.pop(key)
        if due!=t:
            emit({'event':'GRAPH_TEST_MISSING','source_ts_ms':origin,'due_ts_ms':due})
            continue
        emit({'event':'GRAPH_TEST_SCORE','source_ts_ms':origin,'due_ts_ms':due,'horizon_ms':due-origin,'actual_proxy_usd':str(avg),'predictions':record,'absolute_error_usd':{k:str(abs(Decimal(v)-avg)) for k,v in record.items()}})
    if t%1000:
        return
    delayed={}
    for delay in (2600,3200,3400,4600):
        w=window(t-delay)
        if all(v is not None for v in w):
            delayed[str(delay)]=str(sum(w)/300)
    emit({'event':'GRAPH_PROXY','source_ts_ms':t,'raw_usd':str(p),'avg60_usd':str(avg),'display_proxy_by_delay_ms':delayed,'fitted_delay_reference_ms':3333,'target_usd':row.get('target_usd'),'ticker':row.get('ticker'),'decision_age_ms':row['decision_age_ms']})
    for horizon in (1000,3400,5000,10000,30000):
        n=horizon//200
        turnover=(sum(values[n:])+p*n)/300
        pred={'raw_persistence':str(p),'average_persistence':str(avg),'window_turnover_hold':str(turnover)}
        stamp=time.time_ns()//1000000
        if stamp-t>DECISION_MAX_AGE_MS or stamp>=t+horizon:
            continue
        graph_pending[(t+horizon,t)]=pred
        emit({'event':'GRAPH_TEST_FORECAST','source_ts_ms':t,'recorded_ts_ms':stamp,'due_ts_ms':t+horizon,'horizon_ms':horizon,'predictions':pred})

def market_lookup():
    url="https://external-api.kalshi.com/trade-api/v2/markets?series_ticker=KXBTC15M&status=open&limit=100"
    with urlopen(url,timeout=5) as response:
        data=json.load(response,parse_float=Decimal)
    now=time.time()
    candidates=[]
    for m in data.get("markets",[]):
        try:
            ticker=m["ticker"]
            opened=datetime.fromisoformat(m["open_time"].replace("Z","+00:00")).timestamp()
            close=datetime.fromisoformat(m["close_time"].replace("Z","+00:00")).timestamp()
            target=Decimal(str(m["floor_strike"]))
            if ticker.startswith("KXBTC15M-") and opened<=now<close and 0<close-now<=900 and target.is_finite() and target>0:
                candidates.append((ticker,target,close))
        except (KeyError,ValueError,TypeError,ArithmeticError):
            continue
    if len(candidates)!=1:
        return None
    return candidates[0]

async def run():
    key_id=os.getenv("KALSHI_API_KEY_ID","").strip()
    raw=os.getenv("KALSHI_PRIVATE_KEY","").strip()
    if not key_id or not raw:
        print("CONFIG_ERROR",json.dumps({"key_id_present":bool(key_id),"private_key_present":bool(raw)}),flush=True)
        return
    raw=raw.replace("\\n","\n").replace("\r\n","\n")
    # Recover PKCS#8 PEM pasted as a single line, without exposing its contents.
    import re
    import textwrap
    match=re.fullmatch(r"-----BEGIN PRIVATE KEY-----\s*(.*?)\s*-----END PRIVATE KEY-----",raw,re.DOTALL)
    if match:
        body="".join(match.group(1).split())
        raw="-----BEGIN PRIVATE KEY-----\n"+"\n".join(textwrap.wrap(body,64))+"\n-----END PRIVATE KEY-----\n"
    key=None
    for loader in (load_pem_private_key,load_ssh_private_key,load_der_private_key):
        try:
            material=base64.b64decode("".join(raw.split()),validate=True) if loader is load_der_private_key else raw.encode()
            key=loader(material,password=None)
            break
        except Exception:
            pass
    if key is None:
        print("CONFIG_ERROR: private key encoding not recognized; PEM, OpenSSH and base64 DER tested",flush=True)
        return
    if not isinstance(key,Ed25519PrivateKey):
        print("CONFIG_ERROR: parsed key is not Ed25519",flush=True)
        return
    print("CONFIG_OK: credentials present and Ed25519 key parsed",flush=True)
    Thread(target=log_writer,daemon=True).start()
    asyncio.create_task(score_shadow())
    while True:
        try:
            ts=str(time.time_ns()//1000000)
            sig=base64.b64encode(key.sign((ts+"GET"+PATH).encode())).decode()
            headers={"KALSHI-ACCESS-KEY":key_id,"KALSHI-ACCESS-TIMESTAMP":ts,"KALSHI-ACCESS-SIGNATURE":sig}
            async with connect(URL,additional_headers=headers,open_timeout=15) as ws:
                print("AUTHENTICATED_WEBSOCKET",flush=True)
                await ws.send(json.dumps({"id":1,"cmd":"subscribe","params":{"channels":["cfbenchmarks_value_5hz"],"index_ids":["BRTI"]}}))
                market=None
                next_lookup=0
                lookup_task=None
                ticks=deque(maxlen=1000)
                rate_limit_until=0
                while True:
                    frame=await asyncio.wait_for(ws.recv(),timeout=30)
                    received_ns=time.time_ns()
                    processing_start=time.perf_counter_ns()
                    msg=json.loads(frame)
                    typ=msg.get("type")
                    if typ=="error":
                        detail=msg.get("msg",{})
                        print("SUBSCRIPTION_ERROR",detail.get("code") if isinstance(detail,dict) else None,flush=True)
                        break
                    if typ=="subscribed":
                        print("SUBSCRIPTION_ACK",flush=True)
                    if typ=="cfbenchmarks_value_5hz":
                        from decimal import Decimal, InvalidOperation
                        payload=msg.get("msg",{})
                        try:
                            if payload.get("index_id")!="BRTI":
                                continue
                            price=Decimal(str(payload["value_usd"]))
                            source_ms=int(payload["source_ts_ms"])
                            received_ms=received_ns//1000000
                            if not price.is_finite() or price<=0 or not -1000<=received_ms-source_ms<=5000:
                                continue
                        except (KeyError,TypeError,ValueError,InvalidOperation,AttributeError):
                            continue
                        now=time.time()
                        ticks.append((source_ms/1000,str(price)))
                        while ticks and ticks[0][0]<now-125:
                            ticks.popleft()
                        if market and market[2]<=now:
                            market=None
                            next_lookup=0
                        if lookup_task is not None and lookup_task.done():
                            try:
                                market=lookup_task.result()
                                if market and market[2]>now:
                                    print(json.dumps({"event":"MARKET_TARGET","ticker":market[0],"target_usd":str(market[1]),"close_ts":market[2]}),flush=True)
                                else:
                                    market=None
                            except HTTPError as exc:
                                market=None
                                if exc.code==429:
                                    try:
                                        delay=max(1,float(exc.headers.get("Retry-After","10")))
                                    except ValueError:
                                        delay=10
                                    rate_limit_until=time.monotonic()+delay
                                print("MARKET_LOOKUP_HTTP_ERROR",exc.code,flush=True)
                            except Exception as exc:
                                market=None
                                print("MARKET_LOOKUP_ERROR",type(exc).__name__,flush=True)
                            lookup_task=None
                            next_lookup=time.monotonic()+1
                        if market is None and lookup_task is None and time.monotonic()>=max(next_lookup,rate_limit_until):
                            lookup_task=asyncio.create_task(asyncio.to_thread(market_lookup))
                        row={"event":"BRTI_PRICE","index":"BRTI","price_usd":str(price),"source_ts_ms":source_ms,"received_ts_ms":received_ms,"lag_ms":received_ms-source_ms}
                        if market and 0<market[2]-source_ms/1000<=900 and market[2]>now:
                            row.update(ticker=market[0],target_usd=str(market[1]),close_ts=market[2],gap_usd=str(price-market[1]),seconds_remaining=market[2]-source_ms/1000)
                            try:
                                row["velocity_analysis"]=analyze(ticks,market[1],market[2],now) if -50<=received_ms-source_ms<=DECISION_MAX_AGE_MS else {"ready":False,"reason":"timestamp age outside latency budget"}
                            except (ValueError,ArithmeticError,TypeError):
                                row["velocity_analysis"]={"ready":False,"reason":"invalid analysis input"}
                        row['processing_us']=(time.perf_counter_ns()-processing_start)//1000
                        row['decision_ts_ms']=time.time_ns()//1000000
                        row['decision_age_ms']=row['decision_ts_ms']-source_ms
                        row['dropped_log_count']=dropped_logs
                        if row.get('velocity_analysis',{}).get('ready') and not -50<=row['decision_age_ms']<=DECISION_MAX_AGE_MS:
                            row['velocity_analysis']={'ready':False,'reason':'decision age outside latency budget'}
                        emit(row)
                        shadow_checkpoint(row,ticks)
                        graph_shadow(row)
        except Exception as e:
            status=getattr(getattr(e,"response",None),"status_code",None)
            print("CONNECTION_ERROR",type(e).__name__,status,flush=True)
        await asyncio.sleep(15)

if __name__=="__main__":
    asyncio.run(run())
