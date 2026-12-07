"""Experimental paper-only signal engine; no order submission."""
import os,time,math,logging,threading
from collections import deque
import requests
from scipy.stats import norm
import pandas as pd
import psycopg
URL='https://api.exchange.coinbase.com/products/BTC-USD'
K='https://api.elections.kalshi.com/trade-api/v2/markets'
def connect(): return psycopg.connect(os.environ['DATABASE_URL'],connect_timeout=5)
def get(url,params=None):
    r=requests.get(url,params=params,timeout=4);r.raise_for_status();return r.json()
def init():
    with connect() as db:
        db.execute('CREATE TABLE IF NOT EXISTS v6_signals (id BIGSERIAL PRIMARY KEY, recorded TIMESTAMPTZ NOT NULL, ticker TEXT, close_time TIMESTAMPTZ, spot DOUBLE PRECISION, strike DOUBLE PRECISION, probability DOUBLE PRECISION, signal TEXT NOT NULL, reason TEXT, ask DOUBLE PRECISION, fee DOUBLE PRECISION, edge DOUBLE PRECISION, momentum DOUBLE PRECISION, buy_share DOUBLE PRECISION)')
        db.execute('CREATE INDEX IF NOT EXISTS v6_signals_recorded_idx ON v6_signals(recorded DESC)')
def classify(q,momentum,buy,ask,fee,seconds,high_vol):
    if high_vol or seconds<30: return 'YELLOW','Volatility or expiry filter',None
    if q is None or momentum is None or buy is None or ask is None: return 'YELLOW','Missing confirmation or quote',None
    edge=max(q,1-q)-ask-fee
    if q>=.70 and momentum>0 and buy>=.55 and edge>=.05: return 'GREEN','Aligned bullish indicators',edge
    if q<=.30 and momentum<0 and buy<=.45 and edge>=.05: return 'RED','Aligned bearish indicators',edge
    return 'YELLOW','Confidence, flow, momentum or price filter',edge

def run(model_state):
    init(); lock=threading.Lock(); ticks=deque(maxlen=100); shared={}
    def poll_price():
        while True:
            start=time.monotonic()
            try:
                t=get(URL+'/ticker'); stamp=pd.Timestamp(t['time']); price=float(t['price'])
                if price>0 and abs((pd.Timestamp.now(tz='UTC')-stamp).total_seconds())<=8:
                    with lock: ticks.append((time.monotonic(),price,stamp))
            except Exception: logging.warning('V6 price unavailable')
            time.sleep(max(.2,2-(time.monotonic()-start)))
    def poll_market():
        while True:
            start=time.monotonic()
            try:
                end=pd.Timestamp.now(tz='UTC').floor('15min')+pd.Timedelta(minutes=15)
                ms=get(K,{'series_ticker':'KXBTC15M','status':'open','limit':100}).get('markets',[])
                active=[m for m in ms if abs((pd.Timestamp(m['close_time'])-end).total_seconds())<2]
                with lock: shared['market']=(time.monotonic(),active[0] if len(active)==1 else None)
            except Exception: logging.warning('V6 market unavailable')
            time.sleep(max(.2,5-(time.monotonic()-start)))
    def poll_flow():
        while True:
            start=time.monotonic()
            try:
                trades=get(URL+'/trades'); now=pd.Timestamp.now(tz='UTC'); cutoff=now-pd.Timedelta(seconds=15)
                stamps=[pd.Timestamp(t['time']) for t in trades]; recent=[t for t,s in zip(trades,stamps) if cutoff<=s<=now]
                total=sum(float(t['size']) for t in recent); buy=sum(float(t['size']) for t in recent if t['side']=='sell')
                value=buy/total if stamps and min(stamps)<=cutoff and (now-max(stamps)).total_seconds()<8 and total>0 else None
                with lock: shared['flow']=(time.monotonic(),value)
            except Exception: logging.warning('V6 flow unavailable')
            time.sleep(max(.2,5-(time.monotonic()-start)))
    for fn in (poll_price,poll_market,poll_flow): threading.Thread(target=fn,daemon=True).start()
    candidate=None; since=0; previous=None; saved=0; q=None; qtime=0; qkey=None; last_eval=0
    while True:
        start=time.monotonic(); now=pd.Timestamp.now(tz='UTC'); ticker=end=spot=strike=ask=edge=momentum=buy=None; fee=.02; signal='YELLOW'; reason='Waiting for fresh inputs'
        try:
            with lock: ts=list(ticks); mt,m=shared.get('market',(0,None)); ft,buy=shared.get('flow',(0,None))
            if start-ft>10: buy=None
            state=model_state.get('latest'); boundary=now.floor('15min')
            if m and start-mt<=10:
                ticker=m['ticker'];end=pd.Timestamp(m['close_time']);strike=float(m.get('floor_strike') or 0)
            if ts and start-ts[-1][0]<=6 and abs((now-ts[-1][2]).total_seconds())<=8: spot=ts[-1][1]
            if spot and ts:
                old=[x for x in ts if 15<=start-x[0]<=22]
                if old: momentum=math.log(spot/old[-1][1])
            if ticker and end>now and spot and strike and state and state[0]==boundary:
                _,vol,high_vol=state; seconds=(end-now).total_seconds()
                if ticker!=qkey or start-qtime>=15:
                    q=float(norm.sf(math.log(strike/spot)/(vol*math.sqrt(seconds/900)))) if vol>0 else None; qtime=start;qkey=ticker
                if q is not None:
                    raw=m.get('yes_ask_dollars' if q>=.5 else 'no_ask_dollars'); ask=float(raw) if raw else None
                    if ask is not None and not 0<ask<1: ask=None
                    signal,reason,edge=classify(q,momentum,buy,ask,fee,seconds,high_vol)
            else: q=None;qkey=None
            key=(ticker,signal)
            if key!=candidate or start-last_eval>8: candidate=key;since=start
            last_eval=start
            if signal!='YELLOW' and start-since<15: signal='YELLOW';reason='Confirming direction for 15 seconds'
            current=(ticker,signal)
            if current!=previous or start-saved>=30:
                with connect() as db:
                    db.execute('INSERT INTO v6_signals(recorded,ticker,close_time,spot,strike,probability,signal,reason,ask,fee,edge,momentum,buy_share) VALUES (%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s)',(now.to_pydatetime(),ticker,end.to_pydatetime() if end is not None else None,spot,strike,q,signal,reason,ask,fee,edge,momentum,buy))
                previous=current;saved=start
        except Exception: logging.exception('V6 signal cycle failed');candidate=None;q=None;qkey=None
        time.sleep(max(.2,5-(time.monotonic()-start)))
