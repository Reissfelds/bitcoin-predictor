import streamlit as st
import pandas as pd
import numpy as np
import requests
import plotly.graph_objects as go
from sklearn.linear_model import LogisticRegression
from sklearn.pipeline import make_pipeline
from sklearn.preprocessing import StandardScaler
from scipy.stats import norm
from datetime import datetime, timezone

st.set_page_config(page_title='Bitcoin Predictor V2',page_icon='₿',layout='wide')
st.title('₿ Bitcoin Predictor V2')
st.caption('Coinbase BTC/USD • Experimental forecasts • UTC intervals')
URL='https://api.exchange.coinbase.com/products/BTC-USD'
@st.cache_data(ttl=60)
def candles(days):
    end=pd.Timestamp.now(tz='UTC').floor('min'); rows=[]
    for i in range(days*5):
        stop=end-pd.Timedelta(minutes=288*i)
        start=stop-pd.Timedelta(minutes=288)
        r=requests.get(URL+'/candles',params={'granularity':60,'start':start.isoformat(),'end':stop.isoformat()},timeout=15);r.raise_for_status();rows.extend(r.json())
    d=pd.DataFrame(rows,columns=['time','low','high','open','close','volume']).drop_duplicates('time').sort_values('time')
    d.index=pd.to_datetime(d.pop('time'),unit='s',utc=True)
    return d[d.index<end].asfreq('min')
@st.cache_data(ttl=15)
def ticker():
    r=requests.get(URL+'/ticker',timeout=10);r.raise_for_status();return r.json()

def features(d):
    c=d.close; r=np.log(c).diff(); delta=c.diff(); gain=delta.clip(lower=0).ewm(alpha=1/14).mean();loss=(-delta.clip(upper=0)).ewm(alpha=1/14).mean()
    return pd.DataFrame({'r1':r,'r5':np.log(c/c.shift(5)),'r15':np.log(c/c.shift(15)),'ema':c.ewm(span=9).mean()/c.ewm(span=21).mean()-1,'rsi':100-100/(1+gain/loss),'vol':r.rolling(30).std(),'volume':d.volume/d.volume.rolling(30).mean(),'pressure':((c-d.open)/(d.high-d.low).replace(0,np.nan)).fillna(0).rolling(15).mean()},index=d.index).replace([np.inf,-np.inf],np.nan)
@st.cache_data(ttl=60)
def fit(d):
    x=features(d); future=d.close.shift(-15); y=(future>d.close).astype(int); valid=x.notna().all(axis=1)&future.notna()&d.close.notna(); x0=x[valid]; y0=y[valid]; split=int(len(x0)*.7); boundary=x0.index[split]; train=x0.index<boundary-pd.Timedelta(minutes=15); test=(x0.index>=boundary)&(x0.index.minute%15==14)
    model=make_pipeline(StandardScaler(),LogisticRegression(max_iter=500)); model.fit(x0[train],y0[train]); p=model.predict_proba(x0[test])[:,1]; actual=y0[test].to_numpy(); hist=pd.DataFrame({'forecast_up':p,'actual_up':actual},index=x0[test].index); hist['correct']=(p>=.5)==actual
    residual=np.log(future/d.close)[valid][train].dropna().to_numpy(); return model,hist,residual

strike=st.number_input('Target price (USD; 0 = current interval opening price)',min_value=0.,value=0.,step=10.)
@st.fragment(run_every=15)
def dashboard():
    try:
        d=candles(3); tick=ticker(); price=float(tick['price']); now=pd.Timestamp.now(tz='UTC'); stamp=pd.Timestamp(tick['time']); age=(now-stamp).total_seconds()
        if age>120 or (now-d.index[-1]).total_seconds()>180: st.error('Stale market data — forecasts suspended.');return
        model,hist,residual=fit(d); x=features(d).iloc[[-1]]; p=float(model.predict_proba(x)[0,1]); last=d.close.iloc[-1]; start=now.floor('15min'); end=start+pd.Timedelta(minutes=15); seconds=max(0,int((end-now).total_seconds())); opening=d.open.get(start,np.nan)
        if pd.isna(opening) and now.minute%15==0: opening=np.nan
        target=strike if strike>0 else opening
        st.metric('BTC/USD',f'${price:,.2f}');st.caption(f'Last trade: {stamp:%H:%M:%S} UTC');st.metric('Next quarter-hour',f'{seconds//60:02d}:{seconds%60:02d}')
        st.subheader('Next 15 minutes (from latest closed candle)');a,b=st.columns(2);a.metric('Up',f'{p:.1%}');b.metric('Down or flat',f'{1-p:.1%}');st.progress(p)
        st.caption('Logistic regression estimate; not calibrated or guaranteed.')
        st.subheader('Quarter-hour target comparison')
        if pd.notna(target) and target>0:
            sigma=np.std(residual)*np.sqrt(max(seconds,1)/900); q=float(norm.sf(np.log(target/price)/max(sigma,1e-8)));st.metric('Target',f'${target:,.2f}',f'{price-target:+,.2f} vs target');st.metric('Estimated finish above target',f'{q:.1%}')
        else: st.info('Interval opening candle not available yet. Enter a target manually.')
        st.caption('Separate zero-drift volatility model; not a Kalshi quote or settlement feed.')
        recent=d.tail(120);fig=go.Figure(go.Candlestick(x=recent.index,open=recent.open,high=recent.high,low=recent.low,close=recent.close));fig.update_layout(height=400,xaxis_rangeslider_visible=False,margin=dict(l=0,r=0,t=10,b=0));fig.update_yaxes(autorange=True);st.plotly_chart(fig,use_container_width=True)
        window=d.tail(60);a,b=st.columns(2);a.metric('Support (60m low)',f'${window.low.min():,.2f}');b.metric('Resistance (60m high)',f'${window.high.max():,.2f}')
        vol=x['vol'].iloc[0]; baseline=features(d)['vol'].dropna(); level='High' if vol>baseline.quantile(.8) else 'Low' if vol<baseline.quantile(.2) else 'Moderate';st.metric('Volatility',level)
        v=d.tail(15); buy=((v.close-v.low)/(v.high-v.low).replace(0,np.nan)).fillna(.5).clip(0,1); share=float((buy*v.volume).sum()/max(v.volume.sum(),1e-9));st.metric('Estimated buying volume',f'{share:.1%}');st.progress(share);st.caption('Candle-based proxy, not actual aggressor-side trade volume.')
        st.subheader('Historical holdout test');st.metric('Directional accuracy',f'{hist.correct.mean():.1%}');st.caption(f'{len(hist)} non-overlapping 15-minute forecasts; chronological 70/30 split with 15-minute purge. Majority baseline: {max(hist.actual_up.mean(),1-hist.actual_up.mean()):.1%}.')
        st.dataframe(hist.tail(30).sort_index(ascending=False),use_container_width=True)
        st.subheader('Session prediction history'); logs=st.session_state.setdefault('forecasts',{}); t=d.index[-1];
        if t not in logs: logs[t]={'time':t,'price':last,'up_probability':p,'due':t+pd.Timedelta(minutes=15),'result':None}
        for row in logs.values():
            due=row['due'];
            if row['result'] is None and due in d.index and pd.notna(d.close.loc[due]): row['result']=bool((row['up_probability']>=.5)==(d.close.loc[due]>row['price']))
        settled=[r['result'] for r in logs.values() if r['result'] is not None];st.metric('Session accuracy',f'{np.mean(settled):.1%}' if settled else 'Pending');st.dataframe(pd.DataFrame(list(logs.values())).tail(50),use_container_width=True);st.caption('Session-only history; overlapping forecasts; resets on reload or server restart.')
    except Exception as e: st.error(f'Unable to calculate forecast: {e}')
dashboard()
