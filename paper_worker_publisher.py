"""Nonblocking private observation publisher; never submits orders."""
import os, json, time
from queue import Queue, Full
from threading import Thread
from urllib.request import Request, urlopen

class Publisher:
    def __init__(self, worker):
        self.worker = worker
        self.url = os.getenv("PAPER_OBSERVE_URL", "")
        self.token = os.getenv("PAPER_TOKEN", "")
        self.queue = Queue(maxsize=32)
        self.last = 0
        if self.url and self.token:
            Thread(target=self.run, daemon=True).start()

    def publish(self, row):
        if not self.url or not self.token:
            return
        if row.get("event") == "BRTI_PRICE":
            return
        now = time.monotonic()
        if now - self.last < 1:
            return
        self.last = now
        try:
            self.queue.put_nowait(dict(row))
        except Full:
            pass

    def run(self):
        while True:
            row = self.queue.get()
            try:
                body = json.dumps({"worker":self.worker,"observation":row},default=str,allow_nan=False).encode()
                req = Request(self.url, data=body, headers={"Authorization":"Bearer "+self.token,"Content-Type":"application/json"})
                with urlopen(req, timeout=3) as response:
                    if response.status != 200:
                        raise RuntimeError("observation rejected")
            except Exception as exc:
                print(json.dumps({"event":"PAPER_OBSERVE_ERROR","worker":self.worker,"kind":type(exc).__name__}),flush=True)

    def wrap(self, emit):
        def wrapped(row):
            emit(row)
            self.publish(row)
        return wrapped
