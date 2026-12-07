import pandas as pd
import numpy as np
import requests, os, sqlite3
from sklearn.calibration import calibration_curve
from scipy.stats import norm
import plotly.graph_objects as go
from sklearn.linear_model import LogisticRegression
from sklearn.ensemble import RandomForestClassifier, HistGradientBoostingClassifier
from sklearn.pipeline import make_pipeline
from sklearn.preprocessing import StandardScaler
from sklearn.metrics import brier_score_loss
from concurrent.futures import ThreadPoolExecutor
URL='https://api.exchange.coinbase.com/products/BTC-USD'
_history_cache = {}
def history(days, boundary):
    import time, logging
    end=boundary
    start=end-pd.Timedelta(days=days)
    step=pd.Timedelta(minutes=15)
    wanted=pd.date_range(start,end-step,freq=step)
    for t in list(_history_cache):
        if t<start or t>=end: del _history_cache[t]
    missing=[t for t in wanted if t not in _history_cache]
    while missing:
        first=missing[0]
        stop=min(first+288*step,end)
        for attempt in range(7):
            time.sleep(1.5)
            try:
                r=requests.get(URL+'/candles',params={'granularity':900,'start':first.isoformat(),'end':stop.isoformat()},timeout=25)
                if r.status_code==429 or r.status_code>=500:
                    try: delay=float(r.headers.get('Retry-After','0'))
                    except ValueError: delay=0
                    if attempt==6: r.raise_for_status()
                    delay=max(delay,min(120,5*2**attempt))
                    logging.warning('V8 Coinbase HTTP %s; waiting %.0fs',r.status_code,delay)
                    time.sleep(delay)
                    continue
                r.raise_for_status()
                rows=r.json()
                if not isinstance(rows,list): raise ValueError('Invalid candle response')
                for row in rows:
                    if isinstance(row,list) and len(row)==6:
                        t=pd.to_datetime(row[0],unit='s',utc=True)
                        if start<=t<end: _history_cache[t]=row[1:]
                break
            except (requests.Timeout,requests.ConnectionError):
                if attempt==6: raise
                time.sleep(min(120,5*2**attempt))
        missing=[t for t in missing if t>=stop]
        logging.info('V8 historical candles cached: %s / %s',len(_history_cache),len(wanted))
    d=pd.DataFrame.from_dict(_history_cache,orient='index',columns=['low','high','open','close','volume']).reindex(wanted)
    if d.close.notna().mean()<.95 or pd.isna(d.close.iloc[-1]):
        raise RuntimeError('Historical candle coverage insufficient')
    return d
def features(d):
    c=d.close;r=np.log(c).diff();delta=c.diff();g=delta.clip(lower=0).ewm(alpha=1/14).mean();l=(-delta.clip(upper=0)).ewm(alpha=1/14).mean()
    return pd.DataFrame({'r1':r,'r4':np.log(c/c.shift(4)),'r12':np.log(c/c.shift(12)),'ema':c.ewm(span=8).mean()/c.ewm(span=24).mean()-1,'rsi':100-100/(1+g/l),'vol':r.rolling(16).std(),'volume':d.volume/d.volume.rolling(16).mean(),'range':(d.high-d.low)/c},index=d.index).replace([np.inf,-np.inf],np.nan)
def train(d):
    x=features(d);future=d.close.shift(-1);valid=x.notna().all(axis=1)&future.notna()&d.close.notna();X=x[valid];y=(future>d.close)[valid].astype(int)
    if len(X)<200: raise ValueError('Not enough historical data')
    def models(): return {'Logistic':make_pipeline(StandardScaler(),LogisticRegression(max_iter=500)), 'Random forest':RandomForestClassifier(n_estimators=100,max_depth=5,min_samples_leaf=20,random_state=42,n_jobs=1),'Gradient boosting':HistGradientBoostingClassifier(max_iter=80,max_leaf_nodes=7,random_state=42)}
    records=[]; predictions=[]; reliability=[]; baseline_probs=[]
    for a,b in zip([.5,.6,.7,.8,.9],[.6,.7,.8,.9,1.]):
        start=int(len(X)*a);stop=int(len(X)*b);baseline_probs.extend([float(y.iloc[:start-1].mean())]*(stop-start))
    for name in models():
        probs=[];actual=[]
        for a,b in zip([.5,.6,.7,.8,.9],[.6,.7,.8,.9,1.]):
            start=int(len(X)*a);stop=int(len(X)*b);m=models()[name];m.fit(X.iloc[:start-1],y.iloc[:start-1]);p=m.predict_proba(X.iloc[start:stop])[:,1];probs.extend(p);actual.extend(y.iloc[start:stop])
        p=np.array(probs);a=np.array(actual);records.append({'Model':name,'Accuracy':float(np.mean((p>=.5)==a)),'Brier':brier_score_loss(a,p),'Tests':len(a)});reliability.extend({"Model":name,"Forecast":float(q),"Observed":float(f)} for f,q in zip(*calibration_curve(a,p,n_bins=8,strategy="quantile")));m=models()[name];m.fit(X,y);predictions.append(float(m.predict_proba(x.iloc[[-1]])[0,1]))
    return pd.DataFrame(records),predictions,float(max(np.mean(a),1-np.mean(a))),pd.DataFrame(reliability),brier_score_loss(a,baseline_probs)

import time, logging, psycopg
logging.basicConfig(level=logging.INFO, format='%(asctime)s %(levelname)s %(message)s')
K='https://api.elections.kalshi.com/trade-api/v2/markets'
def fetch(url, params=None):
    r=requests.get(url,params=params,timeout=15); r.raise_for_status(); return r.json()
def connect():
    return psycopg.connect(os.environ['DATABASE_URL'],connect_timeout=10)
def init():
    with connect() as db:
        db.execute('CREATE TABLE IF NOT EXISTS cloud_forecasts (time TEXT PRIMARY KEY, recorded TEXT, price DOUBLE PRECISION, probability DOUBLE PRECISION, actual INTEGER)')
        db.execute('CREATE TABLE IF NOT EXISTS cloud_contracts (ticker TEXT PRIMARY KEY, recorded TEXT, close_time TEXT, strike DOUBLE PRECISION, spot DOUBLE PRECISION, probability DOUBLE PRECISION, actual INTEGER)')

def cycle(d,p,boundary):
    now=pd.Timestamp.now(tz='UTC'); end=boundary+pd.Timedelta(minutes=15)
    with connect() as db:
        for (t,) in db.execute('SELECT time FROM cloud_forecasts WHERE actual IS NULL').fetchall():
            nxt=pd.Timestamp(t)+pd.Timedelta(minutes=15)
            if nxt in d.index and pd.notna(d.loc[nxt,'close']):
                db.execute('UPDATE cloud_forecasts SET actual=CASE WHEN %s>price THEN 1 ELSE 0 END WHERE time=%s',(float(d.loc[nxt,'close']),t))
        if now<end and d.index[-1]==boundary-pd.Timedelta(minutes=15) and np.isfinite(p):
            db.execute('INSERT INTO cloud_forecasts VALUES (%s,%s,%s,%s,NULL) ON CONFLICT DO NOTHING',(d.index[-1].isoformat(),now.isoformat(),float(d.close.iloc[-1]),p))
        pending=db.execute('SELECT ticker,close_time FROM cloud_contracts WHERE actual IS NULL ORDER BY close_time LIMIT 100').fetchall()
    for ticker,close in pending:
        if pd.Timestamp(close)>now: continue
        try:
            m=fetch(K+'/'+ticker)['market']
            if m.get('status') in ('settled','finalized') and m.get('result') in ('yes','no'):
                with connect() as db: db.execute('UPDATE cloud_contracts SET actual=%s WHERE ticker=%s',(int(m['result']=='yes'),ticker))
        except Exception: logging.warning('Settlement lookup failed for %s',ticker)
    now=pd.Timestamp.now(tz='UTC'); seconds=(end-now).total_seconds()
    if seconds<=0: return
    markets=fetch(K,{'series_ticker':'KXBTC15M','status':'open','limit':100}).get('markets',[])
    active=[m for m in markets if abs((pd.Timestamp(m['close_time'])-end).total_seconds())<2]
    if len(active)!=1: return
    m=active[0]; strike=float(m.get('floor_strike') or 0)
    tick=fetch(URL+'/ticker'); spot=float(tick['price']); now=pd.Timestamp.now(tz='UTC'); seconds=(end-now).total_seconds()
    vol=float(np.log(d.close).diff().rolling(16).std().iloc[-1])
    if seconds<=0 or abs((now-pd.Timestamp(tick['time'])).total_seconds())>120 or not (strike>0 and spot>0 and vol>0): return
    q=float(norm.sf(np.log(strike/spot)/(vol*np.sqrt(seconds/900))))
    with connect() as db: db.execute('INSERT INTO cloud_contracts VALUES (%s,%s,%s,%s,%s,%s,NULL) ON CONFLICT DO NOTHING',(m['ticker'],now.isoformat(),end.isoformat(),strike,spot,q))
    logging.info('Cycle complete: %s',m['ticker'])

def main():
    import threading, signals
    state={}
    threading.Thread(target=signals.run,args=(state,),daemon=True).start()
    boundary=None; d=None; p=None
    while True:
        try:
            init(); current=pd.Timestamp.now(tz='UTC').floor('15min')
            if boundary!=current:
                candidate=history(90,current)
                if candidate.index[-1]!=current-pd.Timedelta(minutes=15) or not features(candidate).iloc[-1].notna().all(): raise ValueError('Latest closed candle unavailable')
                _,probs,_,_,_=train(candidate); d=candidate; p=float(np.mean(probs)); boundary=current
                v=np.log(d.close).diff().rolling(16).std()
                state["latest"]=(boundary,float(v.iloc[-1]),bool(v.iloc[-1]>v.quantile(.8)))
            cycle(d,p,boundary)
        except Exception as e: logging.error('Cycle failed: %s',type(e).__name__)
        time.sleep(30)
if __name__=='__main__': main()
