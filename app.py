import streamlit as st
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
st.set_page_config(page_title='Bitcoin Predictor V6 Intelligent Signal Engine',layout='wide')
page=st.sidebar.radio("Dashboard",["Predictions","Paper Trading Test"],key="dashboard_page")
if page=="Paper Trading Test":
    from paper_dashboard import render
    render()
    st.stop()
st.title('₿ Bitcoin Predictor V6 Intelligent Signal Engine')
st.caption('Experimental forecasts • Coinbase BTC/USD • UTC • Paper testing only')
URL='https://api.exchange.coinbase.com/products/BTC-USD'
@st.cache_data(ttl=900)
def history(days, boundary):
    end=boundary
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
    records=[]; predictions=[]; reliability=[]; baseline_probs=[]
    for a,b in zip([.5,.6,.7,.8,.9],[.6,.7,.8,.9,1.]):
        start=int(len(X)*a);stop=int(len(X)*b);baseline_probs.extend([float(y.iloc[:start-1].mean())]*(stop-start))
    for name in models():
        probs=[];actual=[]
        for a,b in zip([.5,.6,.7,.8,.9],[.6,.7,.8,.9,1.]):
            start=int(len(X)*a);stop=int(len(X)*b);m=models()[name];m.fit(X.iloc[:start-1],y.iloc[:start-1]);p=m.predict_proba(X.iloc[start:stop])[:,1];probs.extend(p);actual.extend(y.iloc[start:stop])
        p=np.array(probs);a=np.array(actual);records.append({'Model':name,'Accuracy':float(np.mean((p>=.5)==a)),'Brier':brier_score_loss(a,p),'Tests':len(a)});reliability.extend({"Model":name,"Forecast":float(q),"Observed":float(f)} for f,q in zip(*calibration_curve(a,p,n_bins=8,strategy="quantile")));m=models()[name];m.fit(X,y);predictions.append(float(m.predict_proba(x.iloc[[-1]])[0,1]))
    return pd.DataFrame(records),predictions,float(max(np.mean(a),1-np.mean(a))),pd.DataFrame(reliability),brier_score_loss(a,baseline_probs)
@st.fragment(run_every=5)
def cloud_signal():
    import psycopg
    url=os.getenv('CLOUD_DATABASE_URL')
    if not url:
        try: url=st.secrets.get('CLOUD_DATABASE_URL')
        except Exception: pass
    if not url: st.warning('Connect CLOUD_DATABASE_URL to view V6 signals');return
    try:
        with psycopg.connect(url,connect_timeout=5) as db:
            cur=db.execute('SELECT * FROM v6_signals ORDER BY recorded DESC LIMIT 1'); row=cur.fetchone()
            if not row: st.info('Waiting for worker');return
            r=dict(zip([c.name for c in cur.description],row))
            now=pd.Timestamp.now(tz='UTC'); fresh=(now-pd.Timestamp(r['recorded'])).total_seconds()<40 and r['close_time'] is not None and now<pd.Timestamp(r['close_time'])
            color=r['signal'] if fresh else 'YELLOW'; label={'GREEN':'🟢 STRONG UP','RED':'🔴 STRONG DOWN','YELLOW':'🟡 WAIT — NO TRADE'}[color]
            st.markdown('### '+label);st.caption(r['reason'] if fresh else 'Stale or expired worker snapshot')
            a,b,c=st.columns(3);a.metric('BTC snapshot',f"${r['spot']:,.2f}" if r['spot'] is not None else '—');b.metric('Kalshi target',f"${r['strike']:,.2f}" if r['strike'] is not None else '—');c.metric('Time remaining',f"{max(0,int((pd.Timestamp(r['close_time'])-now).total_seconds()))}s" if r['close_time'] else '—')
            if fresh and r['probability'] is not None: st.metric('Above target estimate (uncalibrated)',f"{r['probability']:.1%}")
            st.caption('Paper research only • snapshots every 30 seconds or on signal change • not a live executable quote')
    except Exception: st.warning('V6 worker signal unavailable; wait for deployment or check database connection.')
cloud_signal()

days=st.sidebar.selectbox('Historical training days',[30,60,90],index=2);target=st.sidebar.number_input('Manual market target (0 = interval open)',min_value=0.,value=0.)
try:
    with st.spinner('Loading historical candles and testing models…'): d=history(days,pd.Timestamp.now(tz='UTC').floor('15min'));scores,probs,baseline,reliability,base_brier=train(d)
except Exception as e: st.error(f'Historical data/model unavailable: {e}');st.stop()
fee=st.sidebar.number_input('Hypothetical total fee per contract ($)',min_value=0.,max_value=1.,value=.02,step=.01)
@st.cache_data(ttl=15)
def get_json(url,params=None):
    r=requests.get(url,params=params,timeout=8);r.raise_for_status();return r.json()
@st.fragment(run_every=15)
def live():
    try:
        r=requests.get(URL+'/ticker',timeout=10);r.raise_for_status();tick=r.json();price=float(tick['price']);now=pd.Timestamp.now(tz='UTC');stamp=pd.Timestamp(tick['time']);end=now.floor('15min')+pd.Timedelta(minutes=15);seconds=max(0,int((end-now).total_seconds()))
        st.metric('BTC/USD',f'${price:,.2f}');st.metric('Next quarter-hour',f'{seconds//60:02}:{seconds%60:02}');st.caption(f'Last trade: {stamp}')
        if (now-stamp).total_seconds()>120: st.warning('Stale quote');return
        p=float(np.mean(probs));st.metric('Next full candle up estimate',f'{p:.1%}');st.caption('Forecast is from last closed 15-minute candle, not a rolling 15-minute forecast.')
        fresh=d.index[-1]==now.floor('15min')-pd.Timedelta(minutes=15)
        if not fresh: st.warning('Historical model is stale; refreshing historical data.');st.rerun()
        confidence=max(p,1-p)
        direction='UP' if p>=.5 else 'DOWN'
        signal='NO CLEAR SIGNAL' if confidence<.55 else ('Moderate' if confidence<.65 else 'Strong (unvalidated)')
        c1,c2=st.columns(2);c1.metric('Full candle direction',direction);c2.metric('Directional confidence',f'{confidence:.1%}')
        st.progress(p,text=f'UP {p:.1%} | DOWN {1-p:.1%}')
        st.caption(f'{signal} • heuristic confidence bands, not validated trading signals')
        vol=np.log(d.close).diff().rolling(16).std()
        strike=0; q=None; ticker=None
        st.metric('Estimated closing price (zero-drift proxy)',f'${price:,.2f}')
        st.subheader('Kalshi market comparison')
        try:
            markets=get_json('https://api.elections.kalshi.com/trade-api/v2/markets',{'series_ticker':'KXBTC15M','status':'open','limit':20}).get('markets',[])

            active=[m for m in markets if abs((pd.Timestamp(m['close_time'])-end).total_seconds())<2]
            strike=target if target>0 else float(active[0].get('floor_strike') or 0) if len(active)==1 else 0
            if strike>0 and seconds>0 and vol.iloc[-1]>0:
                q=float(norm.sf(np.log(strike/price)/(vol.iloc[-1]*np.sqrt(seconds/900))))
                ticker=active[0]['ticker'] if len(active)==1 and target==0 else None
                c1,c2=st.columns(2);c1.metric('Kalshi target' if ticker else 'Manual target',f'${strike:,.2f}');c2.metric('Above target (proxy)',f'{q:.1%}')
                st.metric('Target direction (proxy)','ABOVE' if q>=.5 else 'BELOW');st.caption(f'Target ${strike:,.2f}; zero-drift normal model, Coinbase proxy, not calibrated or settlement verified.')
                if len(active)==1 and target==0:
                    m=active[0];ask=float(m.get('yes_ask_dollars') or 0);noask=float(m.get('no_ask_dollars') or 0)
                    if 0<ask<1: st.metric('Illustrative YES net expectation',f'${q-ask-fee:+.3f}')
                    if 0<noask<1: st.metric('Illustrative NO net expectation',f'${1-q-noask-fee:+.3f}')
                    st.caption('Per $1 payout; user-entered fee assumption, no fills or verified settlement. Not a trading signal.')
            else: st.info('No unambiguous target; enter a manual target for a proxy estimate.')
        except Exception as e: st.warning(f'Kalshi comparison unavailable: {e}')
        fig=go.Figure(go.Candlestick(x=d.index[-96:],open=d.open.tail(96),high=d.high.tail(96),low=d.low.tail(96),close=d.close.tail(96)));fig.update_layout(xaxis_rangeslider_visible=False,height=380);st.plotly_chart(fig,use_container_width=True)
        st.metric('Support (4h low)',f'${d.low.tail(16).min():,.2f}');st.metric('Resistance (4h high)',f'${d.high.tail(16).max():,.2f}');st.metric('15m realized volatility',f'{np.log(d.close).diff().tail(16).std():.2%}')
        st.subheader('Market microstructure')
        try:
            book=get_json(URL+'/book',{'level':2}); bids=np.array([[float(x[0]),float(x[1])] for x in book['bids']]); asks=np.array([[float(x[0]),float(x[1])] for x in book['asks']]); mid=(bids[0,0]+asks[0,0])/2
            b=bids[bids[:,0]>=mid*.999,1].sum(); a=asks[asks[:,0]<=mid*1.001,1].sum()
            st.metric('Bid liquidity share within 10 bps',f'{b/(a+b):.1%}' if a+b else 'Unavailable');st.metric('Spread (bps)',f'{(asks[0,0]-bids[0,0])/mid*10000:.2f}')
        except Exception as e: st.warning(f'Order book unavailable: {e}')
        try:
            tr=pd.DataFrame(get_json(URL+'/trades',{'limit':1000}));tr['time']=pd.to_datetime(tr.time,utc=True,format='mixed');tr['size']=tr['size'].astype(float)
            for window in [30,60,300]:
                g=tr[tr.time>=now-pd.Timedelta(seconds=window)]; complete=tr.time.min()<=now-pd.Timedelta(seconds=window)
                st.metric(f'{window}s aggressor buy share',f'{g.loc[g.side=="sell","size"].sum()/g["size"].sum():.1%}' if complete and g['size'].sum()>0 else 'Insufficient coverage')
            st.caption('Maker side inverted; incomplete windows are suppressed.')
        except Exception as e: st.warning(f'Trade flow unavailable: {e}')
        try:
            k=get_json('https://api.kraken.com/0/public/Ticker',{'pair':'XBTUSD'});kp=float(next(iter(k['result'].values()))['c'][0]);st.metric('Kraken last price',f'${kp:,.2f}',f'{(kp/price-1)*10000:.1f} bps vs Coinbase');st.caption('Asynchronous last trades, not executable arbitrage quotes.')
        except Exception as e: st.warning(f'Kraken unavailable: {e}')
        ret=np.log(d.close).diff();vol=ret.rolling(16).std();trend=abs(np.log(d.close.iloc[-1]/d.close.iloc[-17]));threshold=vol.iloc[-1]*4
        st.metric('Market regime','High volatility' if vol.iloc[-1]>vol.quantile(.8) else ('Trending' if trend>threshold else 'Sideways'));st.caption('Heuristic regime and live microstructure are diagnostic only; not trained model inputs.')
        with sqlite3.connect(os.getenv('PREDICTION_DB','predictions_v4.db')) as db:
            db.execute('CREATE TABLE IF NOT EXISTS forecasts (time TEXT PRIMARY KEY, price REAL, probability REAL, actual INTEGER)')
            for t,row in d.dropna(subset=['close']).iterrows():
                prev=t-pd.Timedelta(minutes=15);db.execute('UPDATE forecasts SET actual=CASE WHEN ?>price THEN 1 ELSE 0 END WHERE time=? AND actual IS NULL',(float(row.close),prev.isoformat()))
            if fresh: db.execute('INSERT OR IGNORE INTO forecasts VALUES (?,?,?,NULL)',(d.index[-1].isoformat(),float(d.close.iloc[-1]),p))
            db.execute('CREATE TABLE IF NOT EXISTS target_forecasts (ticker TEXT PRIMARY KEY, recorded TEXT, close_time TEXT, strike REAL, spot REAL, probability REAL, actual INTEGER)')
            if ticker and q is not None:
                db.execute('INSERT OR IGNORE INTO target_forecasts VALUES (?,?,?,?,?,?,NULL)',(ticker,now.isoformat(),end.isoformat(),strike,price,q))
            pending=db.execute('SELECT ticker,close_time FROM target_forecasts WHERE actual IS NULL').fetchall()
            for symbol, close_time in pending[:20]:
                if pd.Timestamp(close_time)>now: continue
                try:
                    m=get_json('https://api.elections.kalshi.com/trade-api/v2/markets/'+symbol).get('market',{})
                    if m.get('result') in ('yes','no') and m.get('status') in ('finalized','settled'):
                        db.execute('UPDATE target_forecasts SET actual=? WHERE ticker=?',(int(m['result']=='yes'),symbol))
                except Exception: pass
            contracts=pd.read_sql_query('SELECT * FROM target_forecasts ORDER BY recorded DESC',db)
            logs=pd.read_sql_query('SELECT * FROM forecasts ORDER BY time DESC',db)
        st.subheader('Kalshi contract history');st.dataframe(contracts,hide_index=True);st.download_button('Export contract history',contracts.to_csv(index=False),'kalshi_predictions.csv');
        st.subheader('Paper prediction history'); settled=logs.dropna(subset=['actual']);st.metric('Recorded directional accuracy',f'{((settled.probability>=.5)==settled.actual).mean():.1%}' if len(settled) else 'Pending');st.caption(f'{len(settled)} resolved forecasts; Coinbase outcomes only. No simulated contract fills.');st.dataframe(logs,hide_index=True);st.download_button('Export history',logs.to_csv(index=False),'predictions.csv');st.caption('Local SQLite survives browser reloads but cloud storage may reset on redeployment. Predictions are recorded only while app runs.')
        if len(settled):
            grouped=settled.assign(confidence=np.maximum(settled.probability,1-settled.probability),correct=(settled.probability>=.5)==settled.actual)
            grouped['band']=pd.cut(grouped.confidence,[.499,.55,.65,1.01],right=False,labels=['Weak','Moderate','Strong'])
            st.dataframe(grouped.groupby('band',observed=True).correct.agg(['count','mean']),use_container_width=True)
            st.metric('Recorded Brier score',f'{np.mean((settled.probability-settled.actual)**2):.4f}')
    except Exception as e: st.error(f'Live dashboard unavailable: {e}')
live()

with st.expander("Historical model testing",expanded=False):
    st.dataframe(scores,hide_index=True);st.caption(f'Majority baseline: {baseline:.1%}. Walk-forward test; one-row purge. Models are not calibrated.')
    if True:
        st.caption(f'Past-only frequency baseline Brier: {base_brier:.4f}. Lower is better. Reliability is diagnostic, not fitted calibration.')
        fig=go.Figure()
        fig.add_scatter(x=[0,1],y=[0,1],name='Ideal',mode='lines')
        for name,g in reliability.groupby('Model'): fig.add_scatter(x=g.Forecast,y=g.Observed,name=name,mode='lines+markers')
        fig.update_layout(xaxis_title='Forecast probability',yaxis_title='Observed frequency',height=350)
        st.plotly_chart(fig,use_container_width=True)

with st.expander('Cloud prediction history', expanded=True):
    import psycopg
    url=os.getenv('CLOUD_DATABASE_URL')
    if not url:
        try: url=st.secrets.get('CLOUD_DATABASE_URL')
        except Exception: pass
    if not url: st.info('Cloud history not connected. Local V5 history remains above.')
    else:
        try:
            with psycopg.connect(url,connect_timeout=10) as db:
                for table,label in [('cloud_forecasts','Cloud directional'),('cloud_contracts','Cloud Kalshi')]:
                    cur=db.execute(f'SELECT * FROM {table} ORDER BY recorded DESC LIMIT 10000')
                    data=pd.DataFrame(cur.fetchall(),columns=[c.name for c in cur.description]); settled=data.dropna(subset=['actual'])
                    st.subheader(label); st.caption(f'{len(settled)} resolved records (latest 10,000)')
                    if len(settled):
                        st.metric(label+' accuracy',f'{((settled.probability>=.5)==settled.actual).mean():.1%}'); st.metric(label+' Brier',f'{np.mean((settled.probability-settled.actual)**2):.4f}')
                    st.dataframe(data,hide_index=True); st.download_button('Export '+label,data.to_csv(index=False),table+'.csv')
        except Exception: st.warning('Cloud history unavailable. Check secret and worker initialization.')

with st.expander('V6 signal research and paper results'):
    try:
        if url:
            with psycopg.connect(url,connect_timeout=5) as db:
                cur=db.execute("SELECT DISTINCT ON (s.ticker) s.*, c.actual FROM v6_signals s LEFT JOIN cloud_contracts c ON c.ticker=s.ticker WHERE s.ticker IS NOT NULL AND s.signal IN ('GREEN','RED') AND s.ask IS NOT NULL AND s.recorded<s.close_time ORDER BY s.ticker,s.recorded,s.id")
                df=pd.DataFrame(cur.fetchall(),columns=[c.name for c in cur.description]); resolved=df.dropna(subset=['actual'])
                if len(resolved):
                    resolved=resolved.copy();resolved['correct']=(resolved.signal=='GREEN')==resolved.actual.astype(bool);resolved['paper_pnl']=resolved.correct.astype(float)-resolved.ask-resolved.fee
                    st.dataframe(resolved.groupby('signal').agg(count=('correct','size'),accuracy=('correct','mean'),paper_pnl=('paper_pnl','sum')))
                st.caption('First qualifying signal per contract; hypothetical ask fill, fixed $0.02 fee, no slippage or actual orders.')
                st.dataframe(df,hide_index=True);st.download_button('Export V6 paper signals',df.to_csv(index=False),'v6_paper.csv')
                cur=db.execute('SELECT * FROM v6_signals ORDER BY recorded DESC LIMIT 2000'); hist=pd.DataFrame(cur.fetchall(),columns=[c.name for c in cur.description]);st.dataframe(hist,hide_index=True);st.download_button('Export signal snapshots',hist.to_csv(index=False),'v6_signals.csv')
    except Exception: st.info('V6 research history not available yet.')
