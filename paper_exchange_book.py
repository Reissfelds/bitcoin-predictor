"""Read-only single-market real-time WebSocket book diagnostics.
Never authorizes execution. Reset on reconnect or sequence gap.
"""
from decimal import Decimal
from math import isfinite

def integer(x):
    if type(x) is not int or x < 0:
        raise ValueError("invalid integer")
    return x

def number(x):
    if isinstance(x,bool):
        raise ValueError("invalid number")
    v=Decimal(str(x))
    if not v.is_finite():
        raise ValueError("nonfinite")
    return v

class Book:
    def __init__(self,ticker):
        self.ticker=ticker
        self.reset()

    def reset(self):
        self.sid=self.seq=self.clock=self.update_ms=self.received_ms=None
        self.levels=None

    def ingest(self,frame,received_ms):
        try:
            return self._ingest(frame,received_ms)
        except (ValueError,KeyError,TypeError,ArithmeticError):
            self.reset()
            raise

    def _ingest(self,f,received_ms):
        received_ms=integer(received_ms)
        kind=f["type"]
        if kind not in ("orderbook_snapshot","orderbook_delta"):
            return
        sid,seq=integer(f["sid"]),integer(f["seq"])
        m=f["msg"]
        if m["market_ticker"]!=self.ticker:
            raise ValueError("wrong market")
        clock=integer(m["clock"])
        sending=integer(f["sending_ts_ms"])
        if sending>received_ms:
            raise ValueError("clock skew")
        if self.seq is not None and (sid!=self.sid or seq!=self.seq+1 or clock<self.clock):
            raise ValueError("resnapshot required")
        if kind=="orderbook_snapshot":
            levels={}
            for side in ("yes","no"):
                levels[side]={}
                for p,q in m.get(side+"_dollars_fp",[]):
                    p,q=number(p),number(q)
                    if not 0<p<1 or q<=0 or p in levels[side]:
                        raise ValueError("invalid level")
                    levels[side][p]=q
            self.levels=levels
            self.update_ms=None
        else:
            if self.levels is None:
                raise ValueError("snapshot required")
            ts=integer(m["ts_ms"])
            if ts>sending or (self.update_ms is not None and ts<self.update_ms):
                raise ValueError("invalid exchange timestamp")
            p,d=number(m["price_dollars"]),number(m["delta_fp"])
            if not 0<p<1:
                raise ValueError("invalid price")
            levels=self.levels[m["side"]]
            q=levels.get(p,Decimal(0))+d
            if q<0:
                raise ValueError("negative depth")
            if q:
                levels[p]=q
            else:
                levels.pop(p,None)
            self.update_ms=ts
        self.sid,self.seq,self.clock,self.received_ms=sid,seq,clock,received_ms

    def report(self,now_ms):
        now_ms=integer(now_ms)
        age=None if self.update_ms is None else now_ms-self.update_ms
        return {"ticker":self.ticker,"sequence":self.seq,"exchange_update_ms":self.update_ms,
                "received_ms":self.received_ms,"update_age_ms":age,
                "recent_update":age is not None and 0<=age<=2000 and now_ms>=self.received_ms,
                "levels":None if self.levels is None else {s:[[str(p),str(q)] for p,q in sorted(b.items())] for s,b in self.levels.items()},
                "execution_enabled":False}
