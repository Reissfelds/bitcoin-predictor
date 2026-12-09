"""V9 paper-only analyst. No order execution. Experimental, uncalibrated."""
import os, time, json, math, logging
from datetime import datetime, timezone
import requests
import numpy as np
import psycopg
from scipy.stats import norm
from worker import fetch, URL, K

KNOWLEDGE = """Analyze only BTC and the supplied timestamped evidence. Distinguish trend from target crossing.
Consider momentum across horizons, volatility, liquidity, volume, mean reversion, and conflicting signals.
Coinbase spot is a proxy, not Kalshi's settlement index; settlement uses a final averaging window.
Do not invent data, news, or certainty. Market quotes are a baseline, not truth.
Return JSON with probability (0 to 1), abstain (boolean), reason (short string).
Abstain when evidence is stale, incomplete, or inconsistent. Paper research only."""
def connect():
    return psycopg.connect(os.environ["DATABASE_URL"],connect_timeout=10)
def init():
    with connect() as db:
        db.execute("""CREATE TABLE IF NOT EXISTS v9_paper_forecasts (
        ticker text, checkpoint integer, model text, recorded timestamptz DEFAULT clock_timestamp(),
        expiry timestamptz, probability double precision CHECK(probability BETWEEN 0 AND 1),
        abstain boolean, evidence jsonb, reason text, actual integer, resolved timestamptz,
        PRIMARY KEY(ticker,checkpoint,model))""")
def ai(evidence):
    key=os.getenv("OPENAI_API_KEY"); model=os.getenv("V9_OPENAI_MODEL")
    if not key or not model: return None
    r=requests.post("https://api.openai.com/v1/chat/completions",headers={"Authorization":"Bearer "+key},
        json={"model":model,"messages":[{"role":"system","content":KNOWLEDGE},{"role":"user","content":json.dumps(evidence)}],
              "response_format":{"type":"json_object"}},timeout=15)
    r.raise_for_status()
    a=json.loads(r.json()["choices"][0]["message"]["content"])
    p=float(a["probability"])
    if not math.isfinite(p) or not 0<=p<=1 or type(a["abstain"]) is not bool: raise ValueError("invalid AI output")
    return p,a["abstain"],str(a["reason"])[:500]
def cycle():
    now=datetime.now(timezone.utc)
    with connect() as db:
        pending=db.execute("SELECT DISTINCT ticker FROM v9_paper_forecasts WHERE actual IS NULL AND expiry<now() LIMIT 30").fetchall()
    for (ticker,) in pending:
        m=fetch(K+"/"+ticker)["market"]
        if m.get("status") in ("settled","finalized") and m.get("result") in ("yes","no"):
            with connect() as db:
                db.execute("UPDATE v9_paper_forecasts SET actual=%s,resolved=now() WHERE ticker=%s AND actual IS NULL",(int(m["result"]=="yes"),ticker))
    markets=fetch(K,{"series_ticker":"KXBTC15M","status":"open","limit":100}).get("markets",[])
    active=[(m,datetime.fromisoformat(m["close_time"].replace("Z","+00:00"))) for m in markets]
    active=[(m,e) for m,e in active if 0<(e-now).total_seconds()<=900]
    if len(active)!=1:return
    m,expiry=active[0]; seconds=(expiry-now).total_seconds()
    checkpoint=next((s for s in (600,300,60) if s-25<=seconds<=s),None)
    if checkpoint is None:return
    with connect() as db:
        if db.execute("SELECT 1 FROM v9_paper_forecasts WHERE ticker=%s AND checkpoint=%s LIMIT 1",(m["ticker"],checkpoint)).fetchone():return
    tick=fetch(URL+"/ticker"); spot=float(tick["price"]); strike=float(m["floor_strike"])
    stamp=datetime.fromisoformat(tick["time"].replace("Z","+00:00"))
    candles=fetch(URL+"/candles",{"granularity":60})
    cutoff=int(datetime.now(timezone.utc).timestamp())//60*60
    rows=sorted({int(r[0]):r for r in candles if int(r[0])<cutoff}.values(),key=lambda r:r[0])[-31:]
    if len(rows)!=31 or rows[-1][0]!=cutoff-60 or any(b[0]-a[0]!=60 for a,b in zip(rows,rows[1:])):return
    if abs((datetime.now(timezone.utc)-stamp).total_seconds())>15 or min(spot,strike)<=0:return
    closes=np.array([r[4] for r in rows]); ret=np.diff(np.log(closes)); sigma=float(np.std(ret,ddof=1))
    if not math.isfinite(sigma) or sigma<=0:return
    seconds=(expiry-datetime.now(timezone.utc)).total_seconds()
    if seconds<=0:return
    e={"asset":"BTC","ticker":m["ticker"],"spot":spot,"spot_time":stamp.isoformat(),"strike":strike,"seconds":seconds,
       "return_1m":float(ret[-1]),"return_5m":float(sum(ret[-5:])),"return_15m":float(sum(ret[-15:])),
       "sigma_1m":sigma,"volume_ratio":float(rows[-1][5]/max(1e-12,np.mean([r[5] for r in rows[:-1]]))),
       "yes_bid_dollars":m.get("yes_bid_dollars"),"yes_ask_dollars":m.get("yes_ask_dollars"),
       "limitations":"No official index or tick order flow; terminal spot proxy only"}
    p=float(norm.sf(math.log(strike/spot)/(sigma*math.sqrt(seconds/60))))
    outputs=[("spot_proxy",p,False,"Uncalibrated zero drift terminal spot proxy")]
    try:
        a=ai(e)
        if a:outputs.append(("ai_analyst",*a))
    except Exception:logging.warning("V9 AI unavailable")
    with connect() as db:
        for model,p,abstain,reason in outputs:
            db.execute("""INSERT INTO v9_paper_forecasts(ticker,checkpoint,model,expiry,probability,abstain,evidence,reason)
            SELECT %s,%s,%s,%s,%s,%s,%s::jsonb,%s WHERE clock_timestamp()<%s ON CONFLICT DO NOTHING""",
            (m["ticker"],checkpoint,model,expiry,p,abstain,json.dumps(e),reason,expiry))
    logging.info("V9 paper checkpoint %s %s models=%s",m["ticker"],checkpoint,[x[0] for x in outputs])
if __name__=="__main__":
    logging.basicConfig(level=logging.INFO)
    init()
    while True:
        try:cycle()
        except Exception as ex:logging.warning("V9 cycle failed: %s",type(ex).__name__)
        time.sleep(10)
