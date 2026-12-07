"""Research primitives; callers must supply fresh, ordered, deduplicated data."""
import math
import numpy as np
from scipy.stats import norm

def momentum(trades, now):
    """Trades: (epoch seconds, price, size, taker side)."""
    result={}
    for window in (15,60,300):
        rows=sorted((t,p) for t,p,_,_ in trades if now-window<=t<=now and p>0)
        if len(rows)<5 or rows[-1][0]-rows[0][0]<.9*window or now-rows[-1][0]>5:
            result[window]=None
            continue
        t=np.array([r[0]-now for r in rows]); p=np.log([r[1] for r in rows])
        result[window]=float(np.polyfit(t,p,1)[0])
    return result

def volume(trades, now, window=60):
    rows=[(v,s) for t,_,v,s in trades if now-window<=t<=now and v>0 and s in ("buy","sell")]
    buy=sum(v for v,s in rows if s=="buy"); sell=sum(v for v,s in rows if s=="sell")
    return {"buy":buy,"sell":sell,"imbalance":(buy-sell)/(buy+sell) if buy+sell else None}

def order_book(bids, asks, depth=10):
    """Price/size pairs from a synchronized, fresh order book."""
    b=sorted([(float(p),float(v)) for p,v in bids if float(p)>0 and float(v)>0],reverse=True)[:depth]
    a=sorted([(float(p),float(v)) for p,v in asks if float(p)>0 and float(v)>0])[:depth]
    if not b or not a or b[0][0]>=a[0][0]: return None
    bv=sum(v for _,v in b); av=sum(v for _,v in a)
    mid=(a[0][0]+b[0][0])/2
    return {"mid":mid,"spread_bps":10000*(a[0][0]-b[0][0])/mid,"imbalance":(bv-av)/(bv+av)}

def volatility(closes):
    """Consecutive equally spaced one-second closes; no missing samples."""
    p=np.asarray(closes,dtype=float)
    if len(p)<301 or not np.isfinite(p).all() or (p<=0).any(): return None
    r=np.diff(np.log(p))
    fast=float(np.std(r[-60:],ddof=1)); slow=float(np.std(r[-300:],ddof=1))
    return {"sigma_per_second":max(fast,slow),"fast":fast,"slow":slow,"ratio":fast/slow if slow else None}

def settlement_proxy(spot,strike,seconds,sigma_per_second):
    """Zero-drift terminal spot proxy, not the official Kalshi settlement average."""
    if not all(math.isfinite(v) and v>0 for v in (spot,strike,seconds,sigma_per_second)): return None
    return float(norm.sf(math.log(strike/spot)/(sigma_per_second*math.sqrt(seconds))))
