"""Nonblocking observation publisher; never submits orders."""
import os, json, time
from queue import Queue, Full
from threading import Thread
from urllib.request import Request, urlopen

def clock_sample(t0,t1,t2,t3):
    if not t0<=t3 or not t1<=t2:
        raise ValueError("clock step")
    delay=(t3-t0)-(t2-t1)
    if not 0<=delay<=200_000_000:
        raise ValueError("clock probe delay")
    return {"offset_ns":(t1-t0+t2-t3)//2,"uncertainty_ns":(delay+1)//2}

class Publisher:
    def __init__(self, worker):
        self.worker = worker
        self.url = os.getenv("PAPER_OBSERVE_URL", "")
        self.token = os.getenv("PAPER_TOKEN", "")
        self.queue = Queue(maxsize=4096)
        self.dropped = 0
        self.clock = None
        self.clock_at = 0.0
        if self.url and self.token:
            Thread(target=self.run, daemon=True).start()

    def publish(self, row):
        if not self.url or not self.token:
            return
        # Benchmark ticks remain excluded; preserve distinct research events.
        if row.get("event") == "BRTI_PRICE":
            return
        try:
            self.queue.put_nowait(dict(row))
        except Full:
            self.dropped += 1
            print(json.dumps({"event":"PAPER_OBSERVE_OVERFLOW","worker":self.worker,"dropped":self.dropped}),flush=True)

    def probe_clock(self):
        self.clock_at=time.monotonic()
        try:
            req=Request(self.url.rsplit('/',1)[0]+'/clock',headers={'Authorization':'Bearer '+self.token})
            m0=time.monotonic_ns(); t0=time.time_ns()
            with urlopen(req,timeout=0.5) as response:
                data=json.loads(response.read(4096))
            t3=time.time_ns(); m3=time.monotonic_ns()
            if abs((t3-t0)-(m3-m0))>2_000_000:
                raise ValueError('local clock stepped')
            self.clock=clock_sample(t0,data['received_ns'],data['sent_ns'],t3)
            print(json.dumps(dict(self.clock,event='PAPER_CLOCK_PROBE',worker=self.worker)),flush=True)
        except Exception as exc:
            self.clock=None
            print(json.dumps(dict(event='PAPER_CLOCK_PROBE_ERROR',worker=self.worker,kind=type(exc).__name__)),flush=True)

    def run(self):
        while True:
            row = self.queue.get()
            try:
                if time.monotonic()-self.clock_at>=10 or self.clock_at==0:
                    self.probe_clock()
                if self.clock is not None and row.get("event")=="ENTRY_EXIT_FORECAST":
                    row=dict(row,clock_probe=dict(self.clock,age_ms=round((time.monotonic()-self.clock_at)*1000)))
                body = json.dumps({"worker":self.worker,"observation":row},default=str,allow_nan=False).encode()
                req = Request(self.url, data=body, headers={"Authorization":"Bearer "+self.token,"Content-Type":"application/json"})
                with urlopen(req, timeout=3) as response:
                    if response.status != 200:
                        raise RuntimeError("observation rejected")
            except Exception as exc:
                print(json.dumps({"event":"PAPER_OBSERVE_ERROR","worker":self.worker,"kind":type(exc).__name__}),flush=True)
            finally:
                self.queue.task_done()

    def wrap(self, emit):
        def wrapped(row):
            emit(row)
            self.publish(row)
        return wrapped
