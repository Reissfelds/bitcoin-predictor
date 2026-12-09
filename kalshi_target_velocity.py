"""Read-only target velocity calculations. Input must be verified official BRTI ticks.
All timestamps are UTC epoch seconds; prices are USD decimal strings.
No execution or trading functionality.
"""
from decimal import Decimal
from math import isfinite
from statistics import median

WINDOWS = (1, 5, 10, 15, 30, 60)

def analyze(ticks, target, expiry, now, max_age=2.0):
    """Return deterministic projections, not calibrated probabilities."""
    target = Decimal(str(target))
    expiry, now = float(expiry), float(now)
    if not target.is_finite() or target <= 0 or not all(map(isfinite,(expiry,now))):
        raise ValueError("invalid market")
    if not 0 < expiry-now <= 900:
        return {"ready":False,"reason":"outside active interval"}
    points = {}
    for t, p in ticks:
        t, p = float(t), Decimal(str(p))
        if isfinite(t) and now-125 <= t <= now and p.is_finite() and p > 0:
            if t in points and points[t] != p:
                return {"ready":False,"reason":"conflicting ticks"}
            points[t] = p
    data = sorted(points.items())
    if not data or now-data[-1][0] > max_age:
        return {"ready":False,"reason":"missing or stale feed"}
    last, price = data[-1]
    remaining = expiry-now
    gap = float(price-target)
    velocities = {}
    for w in WINDOWS:
        series = [(t,p) for t,p in data if t >= last-w]
        if len(series)<3 or series[-1][0]-series[0][0]<0.8*w:
            continue
        xs = [t-series[0][0] for t,p in series]
        ys = [float(p-series[0][1]) for t,p in series]
        mx,my = sum(xs)/len(xs),sum(ys)/len(ys)
        denom = sum((x-mx)**2 for x in xs)
        if denom:
            velocities[w] = sum((x-mx)*(y-my) for x,y in zip(xs,ys))/denom
    if not all(w in velocities for w in (5,15,30,60)):
        return {"ready":False,"reason":"warming up"}
    velocity = median([velocities[w] for w in (5,15,30,60)])
    acceleration = (velocities[5]-velocities[30])/12.5
    crossing = -gap/velocity if gap*velocity<0 else (0.0 if gap==0 else None)
    agreement = sum(v*velocity>0 for v in velocities.values())/len(velocities)
    # Integrate observed prices in elapsed settlement window using zero-order hold.
    start = expiry-60
    observed = 0.0
    if now > start:
        prior = [(t,p) for t,p in data if t<=start]
        if not prior or start-prior[-1][0]>max_age:
            return {"ready":False,"reason":"missing settlement window start"}
        segment = [prior[-1]]+[(t,p) for t,p in data if start<t<=now]
        for i,(t,p) in enumerate(segment):
            end = segment[i+1][0] if i+1<len(segment) else now
            if end-t>max_age:
                return {"ready":False,"reason":"settlement window gap"}
            observed += float(p)*max(0,end-max(start,t))
    # Future portion of final 60 seconds under constant velocity.
    a,b = max(0,start-now),remaining
    future = float(price)*(b-a)+velocity*(b*b-a*a)/2
    projected = (observed+future)/60
    return {"ready":True,"as_of":now,"price":str(price),"target":str(target),
            "seconds_remaining":remaining,"gap_usd":gap,
            "velocity_usd_s":velocity,"velocity_by_window":velocities,
            "acceleration_estimate_usd_s2":acceleration,
            "required_velocity_usd_s":-gap/remaining,
            "crossing_seconds":crossing,
            "crossing_before_expiry":crossing is not None and crossing<=remaining,
            "momentum_agreement":agreement,
            "projected_settlement":projected,
            "projection_direction":"UP" if projected>=float(target) else "DOWN",
            "signal":"WAIT" if agreement<0.75 else "PROJECTION_ONLY",
            "calibrated_probability":None}
