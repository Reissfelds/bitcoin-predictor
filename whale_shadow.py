"""Read-only Coinbase BTC-USD order-flow shadow collector."""
import asyncio
import json
import time
from collections import deque
from decimal import Decimal
import websockets
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from threading import Thread
import os
from paper_worker_publisher import Publisher
paper_publisher=Publisher("v8-whale-shadow")
latest = {'fresh': False}
class Handler(BaseHTTPRequestHandler):
    def do_GET(self):
        if self.path != '/snapshot':
            self.send_error(404); return
        body = json.dumps(latest).encode()
        self.send_response(200); self.send_header('Content-Type','application/json'); self.send_header('Cache-Control','no-store'); self.end_headers(); self.wfile.write(body)
    def log_message(self, *args): pass


WINDOWS = (1, 60, 300, 900)
THRESHOLDS = (100000, 500000, 1000000, 5000000)

class Flow:
    def __init__(self):
        self.trades = deque()
        self.last_id = None
        self.started = time.monotonic()

    def ingest(self, m):
        if m.get("type") != "match" or m.get("product_id") != "BTC-USD":
            return
        tid = int(m["trade_id"])
        if self.last_id is not None:
            if tid <= self.last_id:
                return
            if tid != self.last_id + 1:
                self.trades.clear()
                self.started = time.monotonic()
        self.last_id = tid
        side = {"buy": "sell", "sell": "buy"}[m["side"]]
        value = Decimal(m["price"]) * Decimal(m["size"])
        self.trades.append((time.monotonic(), m["taker_order_id"], side, value))

    def snapshot(self):
        now = time.monotonic()
        while self.trades and self.trades[0][0] < now - 900:
            self.trades.popleft()
        result = {}
        for w in WINDOWS:
            orders = {}
            for t, oid, side, value in self.trades:
                if t >= now - w:
                    key = (oid, side)
                    orders[key] = orders.get(key, Decimal(0)) + value
            buy = sum(v for (_, s), v in orders.items() if s == "buy")
            sell = sum(v for (_, s), v in orders.items() if s == "sell")
            result[str(w)] = {
                "warm": now - self.started >= w,
                "buy_usd": float(buy), "sell_usd": float(sell),
                "imbalance": float((buy-sell)/(buy+sell)) if buy+sell else None,
                "distinct_taker_orders": len(orders),
                "large_orders": [{"order_id": oid, "side": s, "usd": float(v),
                                  "tier": max(x for x in THRESHOLDS if v >= x)}
                                 for (oid,s),v in orders.items() if v >= THRESHOLDS[0]]
            }
        return result

async def run():
    global latest
    while True:
        flow = Flow()
        try:
            async with websockets.connect("wss://ws-feed.exchange.coinbase.com",
                                          open_timeout=10) as ws:
                await ws.send(json.dumps({"type":"subscribe","product_ids":["BTC-USD"],
                                          "channels":["matches","heartbeat"]}))
                last_report = time.monotonic()
                last_match = None
                while True:
                    m = json.loads(await asyncio.wait_for(ws.recv(), timeout=10))
                    if m.get("type") == "error":
                        raise RuntimeError("subscription error")
                    if m.get("type") == "match":
                        flow.ingest(m)
                        last_match = time.monotonic()
                    if m.get("type") == "heartbeat" and flow.last_id is not None:
                        if int(m["last_trade_id"]) > flow.last_id:
                            raise RuntimeError("possible missing trade")
                    now = time.monotonic()
                    if now-last_report >= 1:
                        latest = {"mode":"shadow","source":"coinbase_exchange",
                            "timestamp":time.time(),"fresh":last_match is not None and now-last_match < 5,
                            "windows":flow.snapshot()}
                        print(json.dumps(latest), flush=True)
                        paper_publisher.publish(latest)
                        last_report = now
        except Exception as exc:
            latest = {"mode":"shadow","fresh":False,"error":type(exc).__name__}
            print(json.dumps(latest), flush=True)
            await asyncio.sleep(5)

if __name__ == "__main__":
    Thread(target=ThreadingHTTPServer(("0.0.0.0", int(os.getenv("PORT","8080"))), Handler).serve_forever, daemon=True).start()
    asyncio.run(run())

# Paper observation integration enabled through environment configuration.
