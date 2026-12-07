import streamlit as st
import pandas as pd
import numpy as np
import requests, os, sqlite3
import plotly.graph_objects as go
from sklearn.linear_model import LogisticRegression
from sklearn.ensemble import RandomForestClassifier, HistGradientBoostingClassifier
from sklearn.pipeline import make_pipeline
from sklearn.preprocessing import StandardScaler
from sklearn.metrics import brier_score_loss
from concurrent.futures import ThreadPoolExecutor
st.set_page_config(page_title='Bitcoin Predictor V3',layout='wide')
st.title('₿ Bitcoin Predictor V3')
st.caption('Experimental forecasts • Coinbase BTC/USD • UTC • Paper testing only')
URL='https://api.exchange.coinbase.com/products/BTC-USD'
@st.cache_data(ttl=900)
def history(days):
    end=pd.Timestamp.now(tz='UTC').floor('15min')
    def chunk(i):
        stop=end-pd.Timedelta(minutes=15*288*i)
        start=stop-pd.Timedelta(minutes=15*288)
        r=requests.get(URL+'/candles',params={'granularity':900,'start':start.isoformat(),'end':stop.isoformat()},timeout=20);r.raise_for_status();return r.json()
    with ThreadPoolExecutor(max_workers=2) as pool: rows=sum(pool.map(chunk,range((days+2)//3)),[])
    d=pd.DataFrame(rows,columns=['time','low','high','open','close','volume']).drop_duplicates('time').sort_values('time')
    d.index=pd.to_datetime(d.pop('time'),unit='s',utc=True)
    return d[d.index<end].asfreq('15min')
def features(d):
    c=d.close;r=np.log(c).diff();delta=c.diff();g=delta.clip(lower=0).ewm(alpha=1/14).mean();l=(-delta.clip(upper=0)).ewm(alpha=1/14).mean()
    return pd.DataFrame({'r1':r,'r4':np.log(c/c.shift(4)),'r12':np.log(c/c.shift(12)),'ema':c.ewm(span=8).mean()/c.ewm(span=24).mean()-1,'rsi':100-100/(1+g/l),'vol':r.rolling(16).std(),'volume':d.volume/d.volume.rolling(16).mean(),'range':(d.high-d.low)/c},index=d.index).replace([np.inf,-np.inf],np.nan)
@st.cache_data(ttl=900)
def train(d):
    x=features(d);future=d.close.shift(-1);valid=x.notna().all(axis=1)&future.notna()&d.close.notna();X=x[valid];y=(future>d.close)[valid].astype(int)
    if len(X)<200: raise ValueError('Not enough historical data')
    def models(): return {'Logistic':make_pipeline(StandardScaler(),LogisticRegression(max_iter=500)), 'Random forest':RandomForestClassifier(n_estimators=100,max_depth=5,min_samples_leaf=20,random_state=42,n_jobs=1),'Gradient boosting':HistGradientBoostingClassifier(max_iter=80,max_leaf_nodes=7,random_state=42)}
    records=[]; predictions=[]
    for name in models():
        probs=[];actual=[]
        for a,b in zip([.5,.6,.7,.8,.9],[.6,.7,.8,.9,1.]):
            start=int(len(X)*a);stop=int(len(X)*b);m=models()[name];m.fit(X.iloc[:start-1],y.iloc[:start-1]);p=m.predict_proba(X.iloc[start:stop])[:,1];probs.extend(p);actual.extend(y.iloc[start:stop])
        p=np.array(probs);a=np.array(actual);records.append({'Model':name,'Accuracy':float(np.mean((p>=.5)==a)),'Brier':brier_score_loss(a,p),'Tests':len(a)});m=models()[name];m.fit(X,y);predictions.append(float(m.predict_proba(x.iloc[[-1]])[0,1]))
    return pd.DataFrame(records),predictions,float(max(np.mean(a),1-np.mean(a)))
days=st.selectbox('Historical training days',[30,60,90]);target=st.number_input('Manual market target (0 = interval open)',min_value=0.,value=0.)
try:
    with st.spinner('Loading historical candles and testing models…'): d=history(days);scores,probs,baseline=train(d)
except Exception as e: st.error(f'Historical data/model unavailable: {e}');st.stop()
st.dataframe(scores,hide_index=True);st.caption(f'Majority baseline: {baseline:.1%}. Walk-forward test; one-row purge. Models are not calibrated.')
@st.fragment(run_every=15)
def live():
    try:
        r=requests.get(URL+'/ticker',timeout=10);r.raise_for_status();tick=r.json();price=float(tick['price']);now=pd.Timestamp.now(tz='UTC');stamp=pd.Timestamp(tick['time']);end=now.floor('15min')+pd.Timedelta(minutes=15);seconds=max(0,int((end-now).total_seconds()))
        st.metric('BTC/USD',f'${price:,.2f}');st.metric('Next quarter-hour',f'{seconds//60:02}:{seconds%60:02}');st.caption(f'Last trade: {stamp}')
        if (now-stamp).total_seconds()>120: st.warning('Stale quote');return
        p=float(np.mean(probs));st.metric('Next full candle up estimate',f'{p:.1%}');st.caption('Forecast is from last closed 15-minute candle, not a rolling 15-minute forecast.')
        fresh=d.index[-1]==now.floor('15min')-pd.Timedelta(minutes=15)
        if not fresh: st.warning('Historical model is stale; reload to update.');
        st.info('NO VALIDATED SIGNAL — experimental model; paper testing only')
        fig=go.Figure(go.Candlestick(x=d.index[-96:],open=d.open.tail(96),high=d.high.tail(96),low=d.low.tail(96),close=d.close.tail(96)));fig.update_layout(xaxis_rangeslider_visible=False,height=380);st.plotly_chart(fig,use_container_width=True)
        st.metric('Support (4h low)',f'${d.low.tail(16).min():,.2f}');st.metric('Resistance (4h high)',f'${d.high.tail(16).max():,.2f}');st.metric('15m realized volatility',f'{np.log(d.close).diff().tail(16).std():.2%}')
        try:
            rr=requests.get(URL+'/trades',params={'limit':100},timeout=10);rr.raise_for_status();tr=pd.DataFrame(rr.json());size=tr['size'].astype(float);buy=size[tr.side=='sell'].sum()/size.sum();st.metric('Aggressor buy share (recent trades)',f'{buy:.1%}');st.caption('Coinbase trade side is maker side; sample is not a fixed time window.')
        except Exception as e: st.warning(f'Trade flow unavailable: {e}')
        if target>0: st.metric('Distance from manual target',f'${price-target:,.2f}')
        try:
            rr=requests.get('https://api.elections.kalshi.com/trade-api/v2/markets',params={'series_ticker':'KXBTC15M','status':'open','limit':20},timeout=10);rr.raise_for_status();markets=rr.json().get('markets',[]);st.subheader('Kalshi market quotes');st.dataframe(pd.DataFrame(markets).reindex(columns=['ticker','title','close_time','yes_bid_dollars','yes_ask_dollars','floor_strike']),hide_index=True);st.caption('Quotes only; Coinbase is not the settlement feed.')
        except Exception as e: st.warning(f'Kalshi feed unavailable: {e}')
        with sqlite3.connect('predictions.db') as db:
            db.execute('CREATE TABLE IF NOT EXISTS forecasts (time TEXT PRIMARY KEY, price REAL, probability REAL, actual INTEGER)')
            for t,row in d.dropna(subset=['close']).iterrows():
                prev=t-pd.Timedelta(minutes=15);db.execute('UPDATE forecasts SET actual=CASE WHEN ?>price THEN 1 ELSE 0 END WHERE time=? AND actual IS NULL',(float(row.close),prev.isoformat()))
            if fresh: db.execute('INSERT OR IGNORE INTO forecasts VALUES (?,?,?,NULL)',(d.index[-1].isoformat(),float(d.close.iloc[-1]),p))
            logs=pd.read_sql_query('SELECT * FROM forecasts ORDER BY time DESC',db)
        st.subheader('Paper prediction history');st.dataframe(logs,hide_index=True);st.download_button('Export history',logs.to_csv(index=False),'predictions.csv');st.caption('Local SQLite survives browser reloads but cloud storage may reset on redeployment. Predictions are recorded only while app runs.')
    except Exception as e: st.error(f'Live dashboard unavailable: {e}')
live()
