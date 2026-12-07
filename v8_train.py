"""Offline V8 directional research. No orders, production writes or settlement claims."""
import argparse
import json
import numpy as np
import pandas as pd
from sklearn.base import clone
from sklearn.pipeline import make_pipeline
from sklearn.preprocessing import StandardScaler
from sklearn.linear_model import LogisticRegression
from sklearn.ensemble import RandomForestClassifier, HistGradientBoostingClassifier
from sklearn.metrics import brier_score_loss, log_loss
from worker import features, history
from v8_candles import candle_features

def candidates():
    models = {
        "logistic": make_pipeline(StandardScaler(), LogisticRegression(max_iter=500)),
        "random_forest": RandomForestClassifier(n_estimators=150,max_depth=6,min_samples_leaf=20,n_jobs=1,random_state=42),
        "hist_gradient": HistGradientBoostingClassifier(max_iter=100,max_leaf_nodes=15,random_state=42),
    }
    from xgboost import XGBClassifier
    from lightgbm import LGBMClassifier
    from catboost import CatBoostClassifier
    models.update(xgboost=XGBClassifier(n_estimators=120,max_depth=3,learning_rate=.05,n_jobs=1,random_state=42),
        lightgbm=LGBMClassifier(n_estimators=120,num_leaves=15,learning_rate=.05,n_jobs=1,verbosity=-1,random_state=42),
        catboost=CatBoostClassifier(iterations=120,depth=4,learning_rate=.05,thread_count=1,verbose=False,random_seed=42))
    return models

def market_features(d):
    x=features(d)
    r=np.log(d.close).diff()
    x["momentum_acceleration"]=r.rolling(4).mean()-r.rolling(16).mean()
    x["volume_pressure_proxy"]=((np.sign(r)*d.volume).rolling(8).sum()/d.volume.rolling(8).sum())
    x["volatility_ratio"]=r.rolling(4).std()/r.rolling(32).std()
    x["close_location"]=(d.close-d.low)/(d.high-d.low)
    return x.replace([np.inf,-np.inf],np.nan)

def evaluate(d, include_candles=True):
    x=market_features(d)
    candle_x=candle_features(d)
    # Identical eligible timestamps for baseline and augmented runs.
    eligible=candle_x.notna().all(axis=1)
    if include_candles: x=x.join(candle_x)
    x=x.where(eligible,axis=0)
    future=d.close.shift(-1)
    valid=x.notna().all(axis=1)&future.notna()&d.close.notna()
    X=x.loc[valid]; y=(future>d.close).loc[valid].astype(int)
    if len(X)<500: raise ValueError("Need at least 500 valid candles")
    models=candidates()
    records=[]
    for left,right in zip([.5,.6,.7,.8,.9],[.6,.7,.8,.9,1.]):
        start,stop=int(len(X)*left),int(len(X)*right)
        train=X.iloc[:start-1]; labels=y.iloc[:start-1]
        test=X.iloc[start:stop]; actual=y.iloc[start:stop]
        if labels.nunique()<2: raise ValueError("Training fold has one class")
        predictions={"historical_rate":np.full(len(test),labels.mean()),"coin_flip":np.full(len(test),.5)}
        for name,model in models.items():
            fitted=clone(model).fit(train,labels)
            predictions[name]=fitted.predict_proba(test)[:,1]
        predictions["equal_ensemble"]=np.mean([predictions[k] for k in models],axis=0)
        for name,p in predictions.items():
            for t,q,a in zip(test.index,p,actual):
                records.append((t.isoformat(),name,float(q),int(a)))
    out=pd.DataFrame(records,columns=["candle","model","probability","actual"])
    scores=[]
    for name,g in out.groupby("model"):
        p=g.probability; a=g.actual
        scores.append(dict(model=name,tests=len(g),accuracy=float(((p>=.5)==a).mean()),brier=float(brier_score_loss(a,p)),log_loss=float(log_loss(a,p,labels=[0,1]))))
    return out,sorted(scores,key=lambda v:v["brier"])

if __name__=="__main__":
    parser=argparse.ArgumentParser()
    parser.add_argument("--no-candles",action="store_true",help="Matched-sample feature ablation")
    parser.add_argument("--days",type=int,default=90)
    parser.add_argument("--csv",help="Optional OHLCV CSV with time in UTC ISO format")
    parser.add_argument("--output",default="v8_directional_predictions.csv")
    args=parser.parse_args()
    boundary=pd.Timestamp.now(tz="UTC").floor("15min")
    if args.csv:
        d=pd.read_csv(args.csv)
        d.index=pd.to_datetime(d.pop("time"),utc=True)
        d=d.sort_index()
        if d.index.has_duplicates: raise ValueError("Duplicate candle timestamps")
        d=d.loc[d.index<boundary].asfreq("15min")
    else:
        d=history(args.days,boundary)
    predictions,scores=evaluate(d,include_candles=not args.no_candles)
    predictions.to_csv(args.output,index=False)
    print(json.dumps(scores,indent=2))
