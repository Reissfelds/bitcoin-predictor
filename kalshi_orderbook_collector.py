"""Independent read-only market data diagnostics. No order submission."""
import asyncio, base64, json, os, time
from cryptography.hazmat.primitives.serialization import load_pem_private_key, load_ssh_private_key, load_der_private_key
from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PrivateKey
from websockets.asyncio.client import connect
from kalshi_feed_probe import market_lookup, URL, PATH
from paper_exchange_book import Book
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
import threading, socket

latest = None

class QuoteHandler(BaseHTTPRequestHandler):
    def do_GET(self):
        if self.path != '/quote':
            self.send_error(404)
            return
        report = latest
        now = time.time_ns()//1000000
        if report is None or not report['recent_update'] or not 0 <= now-report['exchange_update_ms'] <= 2000:
            self.send_error(503)
            return
        body = json.dumps(dict(report, update_age_ms=now-report['exchange_update_ms'])).encode()
        self.send_response(200)
        self.send_header('Content-Type','application/json')
        self.send_header('Content-Length',str(len(body)))
        self.end_headers()
        self.wfile.write(body)
    def log_message(self,*args):
        pass

class QuoteServer(ThreadingHTTPServer):
    daemon_threads = True
    address_family = socket.AF_INET6
    def server_bind(self):
        self.socket.setsockopt(socket.IPPROTO_IPV6,socket.IPV6_V6ONLY,0)
        super().server_bind()

def credentials():
    key_id=os.getenv("KALSHI_API_KEY_ID","").strip()
    raw=os.getenv("KALSHI_PRIVATE_KEY","").strip()
    if not key_id or not raw:
        print("CONFIG_ERROR",json.dumps({"key_id_present":bool(key_id),"private_key_present":bool(raw)}),flush=True)
        raise ValueError("credential configuration invalid")
    raw=raw.replace("\\n","\n").replace("\r\n","\n")
    # Recover PKCS#8 PEM pasted as a single line, without exposing its contents.
    import re
    import textwrap
    match=re.fullmatch(r"-----BEGIN PRIVATE KEY-----\s*(.*?)\s*-----END PRIVATE KEY-----",raw,re.DOTALL)
    if match:
        body="".join(match.group(1).split())
        raw="-----BEGIN PRIVATE KEY-----\n"+"\n".join(textwrap.wrap(body,64))+"\n-----END PRIVATE KEY-----\n"
    key=None
    for loader in (load_pem_private_key,load_ssh_private_key,load_der_private_key):
        try:
            material=base64.b64decode("".join(raw.split()),validate=True) if loader is load_der_private_key else raw.encode()
            key=loader(material,password=None)
            break
        except Exception:
            pass
    if key is None:
        print("CONFIG_ERROR: private key encoding not recognized; PEM, OpenSSH and base64 DER tested",flush=True)
        raise ValueError("credential configuration invalid")
    if not isinstance(key,Ed25519PrivateKey):
        print("CONFIG_ERROR: parsed key is not Ed25519",flush=True)
        raise ValueError("credential configuration invalid")
    return key_id,key

def subscription(ticker):
    return {"id":1,"cmd":"subscribe","params":{"channels":["orderbook_delta"],"market_tickers":[ticker]}}

def process(book, frame, received_ms):
    if frame.get("type")=="error":
        raise ValueError("subscription error")
    if frame.get("type") not in ("orderbook_snapshot","orderbook_delta"):
        return None
    book.ingest(frame,received_ms)
    report=book.report(received_ms)
    return {"event":"ORDERBOOK_DIAGNOSTIC",**report}

async def run():
    global latest
    key_id,key=credentials()
    while True:
        latest=None
        try:
            market=await asyncio.to_thread(market_lookup)
            if market is None:
                await asyncio.sleep(5)
                continue
            ticker,_,close=market
            book=Book(ticker)
            ts=str(time.time_ns()//1000000)
            sig=base64.b64encode(key.sign((ts+"GET"+PATH).encode())).decode()
            headers={"KALSHI-ACCESS-KEY":key_id,"KALSHI-ACCESS-TIMESTAMP":ts,"KALSHI-ACCESS-SIGNATURE":sig}
            async with connect(URL,additional_headers=headers,open_timeout=15) as ws:
                await ws.send(json.dumps(subscription(ticker)))
                last=0
                while time.time()<close:
                    frame=json.loads(await asyncio.wait_for(ws.recv(),timeout=min(30,max(.1,close-time.time()))))
                    received=time.time_ns()//1000000
                    result=process(book,frame,received)
                    if result is not None:
                        latest=result
                        if received-last>=1000:
                            print(json.dumps(result),flush=True)
                            last=received
                latest=None
        except Exception as exc:
            latest=None
            print(json.dumps({"event":"ORDERBOOK_RECONNECT","kind":type(exc).__name__}),flush=True)
            await asyncio.sleep(5)

if __name__=="__main__":
    server=QuoteServer(("::",int(os.getenv("PORT","8080"))),QuoteHandler)
    threading.Thread(target=server.serve_forever,daemon=True).start()
    asyncio.run(run())
