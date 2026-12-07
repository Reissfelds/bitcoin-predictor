"""Research features for completed, regularly spaced OHLCV candles."""
import numpy as np
import pandas as pd

def candle_features(d):
    o,h,l,c,v=(d[k] for k in ("open","high","low","close","volume"))
    span=(h-l).replace(0,np.nan)
    body=(c-o).abs()
    upper=(h-pd.concat([o,c],axis=1).max(axis=1))/span
    lower=(pd.concat([o,c],axis=1).min(axis=1)-l)/span
    b=body/span
    up=c>o; down=c<o
    prior_down=c.shift(1)<c.shift(4)
    prior_up=c.shift(1)>c.shift(4)
    x=pd.DataFrame(index=d.index)
    x["body_strength"]=(c-o)/span
    x["upper_wick"]=upper
    x["lower_wick"]=lower
    x["doji"]=(b<=.1).astype(float)
    x["hammer"]=(prior_down&(lower>=.6)&(upper<=.15)&(b<=.35)).astype(float)
    x["shooting_star"]=(prior_up&(upper>=.6)&(lower<=.15)&(b<=.35)).astype(float)
    x["bull_engulf"]=(prior_down&up&down.shift(1,fill_value=False)&(o<=c.shift(1))&(c>=o.shift(1))).astype(float)
    x["bear_engulf"]=(prior_up&down&up.shift(1,fill_value=False)&(o>=c.shift(1))&(c<=o.shift(1))).astype(float)
    x["three_soldiers"]=(up.rolling(3).sum().eq(3)&c.gt(c.shift(1))&c.shift(1).gt(c.shift(2))&b.rolling(3).min().ge(.5)).astype(float)
    x["three_crows"]=(down.rolling(3).sum().eq(3)&c.lt(c.shift(1))&c.shift(1).lt(c.shift(2))&b.rolling(3).min().ge(.5)).astype(float)
    midpoint=(o.shift(2)+c.shift(2))/2
    x["morning_star_proxy"]=(down.shift(2,fill_value=False)&(b.shift(2)>.5)&(b.shift(1)<.3)&up&(b>.5)&(c>midpoint)).astype(float)
    x["evening_star_proxy"]=(up.shift(2,fill_value=False)&(b.shift(2)>.5)&(b.shift(1)<.3)&down&(b>.5)&(c<midpoint)).astype(float)
    resistance=h.shift(1).rolling(20).max()
    support=l.shift(1).rolling(20).min()
    x["breakout_up"]=(c>resistance).astype(float)
    x["breakout_down"]=(c<support).astype(float)
    x["failed_breakout_up"] = ((h>resistance)&(c<=resistance)).astype(float)
    x["failed_breakout_down"] = ((l<support)&(c>=support)).astype(float)
    x["compression"]=span.rolling(4).mean()/span.shift(4).rolling(20).mean()
    x["relative_volume"]=v/v.shift(1).rolling(20).mean()
    x["body_acceleration"]=x.body_strength-x.body_strength.shift(1)
    x["direction_persistence"]=np.sign(c-o).rolling(5).mean()
    x["distance_resistance"]=(resistance-c)/c
    x["distance_support"]=(c-support)/c
    valid=d[["open","high","low","close","volume"]].notna().all(axis=1).rolling(28).sum().eq(28)
    return x.replace([np.inf,-np.inf],np.nan).where(valid,axis=0).add_prefix("candle_")
