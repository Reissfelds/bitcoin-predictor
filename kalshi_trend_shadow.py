"""Isolated prospective trend ablation test; no trading."""
import asyncio, time, os, json
from decimal import Decimal
from datetime import datetime, timezone
from urllib.parse import urlencode
from urllib.request import urlopen, Request
import psycopg
import kalshi_feed_probe as feed
from paper_worker_publisher import Publisher

state={}
HORIZONS=(600,300,180,60,30,15,5)
WINDOWS=(5,15,30,60)
# Observed p95 ingress age 316ms; bounded diagnostic-only tolerance.
# Does not change exchange timestamps or execution freshness.
TREND_MAX_AGE_MS=400

def get_trends():
    boundary=int(time.time())//60*60
    iso=lambda t: datetime.fromtimestamp(t,timezone.utc).isoformat()
    query=urlencode({"granularity":60,"start":iso(boundary-3660),"end":iso(boundary)})
    req=Request('https://api.exchange.coinbase.com/products/BTC-USD/candles?'+query,headers={'User-Agent':'Reissfelds-shadow-research','Cache-Control':'no-cache'})
    with urlopen(req,timeout=8) as response:
        rows=json.load(response)
    if not isinstance(rows, list):
        raise ValueError('unexpected candle response format')
    closes={int(r[0]):Decimal(str(r[4])) for r in rows if isinstance(r, list) and len(r)==6 and int(r[0])<boundary}
    last=boundary-60
    missing=[t for t in range(last-3600,last+1,60) if t not in closes]
    if missing:
        raise ValueError(f'incomplete closed candle history: missing={len(missing)}, newest={max(closes, default=0)}, expected={last}')
    if any(not p.is_finite() or p<=0 for p in closes.values()):
        raise ValueError('invalid candle price')
    trends={str(w):float(closes[last]/closes[last-w*60]-1) for w in WINDOWS}
    return {'boundary':boundary,'returns':trends}

def get_v8():
    with psycopg.connect(os.environ['DATABASE_URL'],connect_timeout=5,options='-c default_transaction_read_only=on') as db:
        rows=db.execute("""SELECT DISTINCT ON (timeframe) timeframe, probability, extract(epoch from recorded), extract(epoch from expiry)
           FROM v82_forecasts WHERE version='v8.2' AND model='equal_ensemble'
           AND recorded<=clock_timestamp() AND expiry>clock_timestamp()
           AND timeframe IN ('5M','15M','1H') ORDER BY timeframe, boundary DESC""").fetchall()
    return {r[0]:{'p':float(r[1]),'recorded':float(r[2]),'expiry':float(r[3])} for r in rows}

async def refresh():
    while True:
        try:
            trends=await asyncio.to_thread(get_trends)
            state['trend']=trends
            feed.emit({'event':'TREND_INPUT','boundary':trends['boundary'],'returns':trends['returns']})
        except Exception as e:
            # Keep the last complete history only within the existing 90s checkpoint gate.
            if time.time()-state.get('trend',{}).get('boundary',0)>90:
                state.pop('trend',None)
            feed.emit({'event':'TREND_INPUT_ERROR','kind':type(e).__name__,'detail':str(e) if isinstance(e, ValueError) else 'candle fetch failed'})
        try:
            state['v8']=await asyncio.to_thread(get_v8)
            feed.emit({'event':'TREND_V8_INPUT','inputs':state['v8']})
        except Exception as e:
            state.pop('v8',None)
            feed.emit({'event':'TREND_V8_ERROR','kind':type(e).__name__})
        await asyncio.sleep(15)

def checkpoint(row,ticks):
    if 'ticker' not in row or not -50<=row['decision_age_ms']<=TREND_MAX_AGE_MS:
        return
    remaining=row['close_ts']-row['decision_ts_ms']/1000
    h=next((h for h in HORIZONS if h-1<=remaining<=h),None)
    k=(row['ticker'],h)
    if h is None or k in feed.forecasts:
        return
    a=row.get('velocity_analysis',{})
    if not a.get('ready'):
        return
    now=row['decision_ts_ms']/1000
    trend=state.get('trend',{})
    if not 0<=now-trend.get('boundary',0)<=90:
        return
    target=float(row['target_usd'])
    projection=float(a['projected_settlement'])
    baseline='UP' if projection>=target else 'DOWN'
    def agree(values):
        if not values or any(v==0 for v in values):
            return 'WAIT'
        if all(v>0 for v in values) and baseline=='UP':
            return 'UP'
        if all(v<0 for v in values) and baseline=='DOWN':
            return 'DOWN'
        return 'WAIT'
    ret=trend['returns']
    v8={k:v for k,v in state.get('v8',{}).items() if v['recorded']<=now<v['expiry']}
    preds={'velocity_ungated':baseline,'velocity_30m_gate':agree([ret['30']]),'velocity_1h_gate':agree([ret['60']]),'velocity_long_gate':agree([ret['30'],ret['60']]),'velocity_all_trends_gate':agree(list(ret.values()))}
    preds['velocity_v8_gate']=agree([v['p']-.5 for v in v8.values()]) if all(k in v8 for k in ('5M','15M','1H')) else 'WAIT'
    stamp=time.time_ns()//1000000
    if stamp>=row['close_ts']*1000 or stamp-row['source_ts_ms']>TREND_MAX_AGE_MS:
        return
    record={'event':'SHADOW_FORECAST','experiment':'long_trend_ablation_v1','ticker':row['ticker'],'horizon':h,'source_ts_ms':row['source_ts_ms'],'recorded_ts_ms':stamp,'close_ts':row['close_ts'],'target_usd':row['target_usd'],'predictions':preds,'returns':ret,'trend_boundary':trend['boundary'],'v8_inputs':v8}
    feed.forecasts[k]=record
    feed.emit(record)

async def main():
    feed.emit=Publisher("kalshi-trend-shadow").wrap(feed.emit)
    feed.DECISION_MAX_AGE_MS=TREND_MAX_AGE_MS
    feed.emit({'event':'TREND_LATENCY_POLICY','max_age_ms':TREND_MAX_AGE_MS,'mode':'shadow_only'})
    feed.shadow_checkpoint=checkpoint
    feed.graph_shadow=lambda row: None
    asyncio.create_task(refresh())
    await feed.run()

if __name__=='__main__':
    asyncio.run(main())
