"""Private paper-only execution service; never submits exchange orders."""
import os, json, time, hmac, sqlite3
from urllib.request import urlopen
from urllib.error import URLError
import threading

def validate_book_age(data, now_ms):
    ts=data.get('exchange_update_ms')
    if type(ts) is not int or not 0 <= now_ms-ts <= 2000:
        raise ValueError('stale or invalid exchange timestamp')
    return now_ms-ts

def read_market_data(url):
    with urlopen(url,timeout=2) as response:
        data=json.loads(response.read(65536))
    now=time.time_ns()//1000000
    if data.get('execution_enabled') is not False or data.get('recent_update') is not True or not data.get('levels'):
        raise ValueError('unverified or stale diagnostic book')
    validate_book_age(data, now)
    return data

def prune_expired_books(db, now=None):
    # Raw quote cache only; never touch observations, forecasts or ledger.
    cutoff = int(((time.time() if now is None else now)-3600)*1000)
    deleted = 0
    for _ in range(100):
        cur = db.execute("DELETE FROM market_book_history WHERE rowid IN (SELECT rowid FROM market_book_history WHERE exchange_ms < ? ORDER BY exchange_ms LIMIT 100)", (cutoff,))
        deleted += cur.rowcount
        if cur.rowcount < 100:
            break
    print(json.dumps({"event":"PAPER_STORAGE_RETENTION","deleted_books":deleted,"retention_seconds":3600,"free_pages":db.execute("PRAGMA freelist_count").fetchone()[0]}),flush=True)
    return deleted

def monitor_market_data(url, path):
    db=sqlite3.connect(path,timeout=10,isolation_level=None)
    db.execute('CREATE TABLE IF NOT EXISTS market_book_history (ticker TEXT NOT NULL, sequence INTEGER NOT NULL, exchange_ms INTEGER NOT NULL, captured_ms INTEGER NOT NULL, payload TEXT NOT NULL, PRIMARY KEY(ticker,sequence))')
    db.execute('CREATE INDEX IF NOT EXISTS market_book_time ON market_book_history(exchange_ms)')
    next_prune=0
    while True:
        try:
            if time.monotonic()>=next_prune:
                next_prune=time.monotonic()+60
                prune_expired_books(db)
            data=read_market_data(url)
            payload=json.dumps(data,allow_nan=False)
            db.execute('BEGIN IMMEDIATE')
            try:
                captured=time.time_ns()//1000000
                validate_book_age(data,captured)
                db.execute('INSERT OR IGNORE INTO market_book_history VALUES (?,?,?,?,?)',(data['ticker'],data['sequence'],data['exchange_update_ms'],captured,payload))
                db.execute('COMMIT')
            except BaseException:
                if db.in_transaction:
                    db.execute('ROLLBACK')
                raise
            age=validate_book_age(data,time.time_ns()//1000000)
            print(json.dumps({'event':'PAPER_MARKET_DATA_CONNECTED','ticker':data['ticker'],'sequence':data['sequence'],'age_ms':age,'execution_enabled':False}),flush=True)
        except (OSError,ValueError,KeyError,TypeError,sqlite3.Error) as exc:
            print(json.dumps({'event':'PAPER_MARKET_DATA_UNAVAILABLE','kind':type(exc).__name__}),flush=True)
        time.sleep(0.5)
from http.server import HTTPServer, BaseHTTPRequestHandler
from paper_execution_bridge import ExecutionBridge
from paper_live_observation_link import inspect
from paper_live_signal_adapter import classify
from paper_observation_alignment import align

def main():
    token = os.environ["PAPER_TOKEN"]
    if len(token) < 32:
        raise ValueError("PAPER_TOKEN too short")
    path = os.environ.get("PAPER_DB", "/data/paper.sqlite")
    if not os.path.isdir(os.path.dirname(path)):
        raise RuntimeError("persistent storage unavailable")
    # Persist session identity across restarts; explicit start required.
    session = os.environ["PAPER_SESSION"]
    start = float(os.environ["PAPER_START"])
    bridge = ExecutionBridge(path, session, start)
    from paper_replay_coordinator import WORKERS
    observations = sqlite3.connect(path, isolation_level=None)
    observations.execute("CREATE TABLE IF NOT EXISTS worker_observations (worker TEXT PRIMARY KEY, received REAL NOT NULL, count INTEGER NOT NULL, payload TEXT NOT NULL)")
    observations.execute("CREATE TABLE IF NOT EXISTS worker_observation_history (id INTEGER PRIMARY KEY, worker TEXT NOT NULL, received REAL NOT NULL, payload TEXT NOT NULL)")
    observations.execute("CREATE INDEX IF NOT EXISTS observation_history_worker ON worker_observation_history(worker,id)")
    observations.execute("CREATE TABLE IF NOT EXISTS observation_alignment (observation_id INTEGER PRIMARY KEY, worker TEXT NOT NULL, status TEXT NOT NULL, payload TEXT NOT NULL)")
    class Handler(BaseHTTPRequestHandler):
        def send_json(self, status, body):
            data = json.dumps(body, allow_nan=False).encode()
            self.send_response(status)
            self.send_header("Content-Type", "application/json")
            self.send_header("Content-Length", str(len(data)))
            self.end_headers()
            self.wfile.write(data)
        def authorized(self):
            return hmac.compare_digest(self.headers.get("Authorization",""), "Bearer " + token)
        def do_GET(self):
            request_received_ns=time.time_ns()
            if self.path == "/health":
                return self.send_json(200, {"status":"ok","mode":"paper_only"})
            if not (self.authorized() or (os.environ.get("PAPER_READ_TOKEN") and hmac.compare_digest(self.headers.get("Authorization",""), "Bearer " + os.environ["PAPER_READ_TOKEN"]))):
                return self.send_json(401, {"error":"unauthorized"})
            if self.path == "/clock":
                return self.send_json(200,{"received_ns":request_received_ns,"sent_ns":time.time_ns(),"mode":"read_only"})
            if self.path == "/market-data":
                url=os.environ.get("PAPER_MARKET_DATA_URL")
                if not url:
                    return self.send_json(503,{"error":"collector not configured"})
                try:
                    return self.send_json(200,read_market_data(url))
                except (OSError,ValueError,KeyError,TypeError):
                    return self.send_json(503,{"error":"fresh collector quote unavailable"})
            if self.path == "/history":
                snapshot = bridge.replay.snapshot()
                return self.send_json(200, {"session":session,"workers":{w:{"journal":a["journal"][-200:]} for w,a in snapshot.items()}})
            if self.path == "/archive-status":
                try:
                    n,first,last=observations.execute("SELECT count(*),min(exchange_ms),max(exchange_ms) FROM market_book_history").fetchone()
                    return self.send_json(200,{"mode":"read_only","books":n,"first_exchange_ms":first,"last_exchange_ms":last,"observations":observations.execute("SELECT count(*) FROM worker_observation_history").fetchone()[0]})
                except sqlite3.Error:
                    return self.send_json(503,{"error":"archive not ready"})
            if self.path == "/observation-history":
                rows = observations.execute("SELECT id,worker,received,payload FROM worker_observation_history ORDER BY id DESC LIMIT 200").fetchall()
                return self.send_json(200, {"mode":"read_only","observations":[dict(id=i,worker=w,received=t,observation=json.loads(p)) for i,w,t,p in reversed(rows)]})
            if self.path == "/alignment-status":
                rows=observations.execute("SELECT worker,status,count(*) FROM observation_alignment GROUP BY worker,status").fetchall()
                return self.send_json(200,{"mode":"read_only","counts":[dict(worker=w,status=s,count=n) for w,s,n in rows]})
            if self.path == "/diagnostics":
                rows = observations.execute("SELECT worker,received,payload FROM worker_observations").fetchall()
                return self.send_json(200, {"mode":"read_only","workers":{w:dict(inspect(w,json.loads(p)),received=t) for w,t,p in rows}})
            if self.path == "/connections":
                rows = observations.execute("SELECT worker,received,count FROM worker_observations").fetchall()
                return self.send_json(200, {"workers": {w:{"received":t,"count":n} for w,t,n in rows}})
            if self.path == "/report":
                return self.send_json(200, {"session":session,"start":start,"workers":bridge.report()})
            return self.send_json(404, {"error":"not found"})
        def do_POST(self):
            if not self.authorized():
                return self.send_json(401, {"error":"unauthorized"})
            if self.path not in ("/execute", "/observe"):
                return self.send_json(404, {"error":"not found"})
            try:
                size = int(self.headers.get("Content-Length","0"))
                if not 0 < size <= 65536:
                    raise ValueError("invalid body length")
                data = json.loads(self.rfile.read(size))
                if not isinstance(data, dict):
                    raise ValueError("invalid request object")
                if self.path == "/observe":
                    worker = data["worker"]
                    if worker not in WORKERS or not isinstance(data["observation"], dict):
                        raise ValueError("invalid worker observation")
                    received = time.time()
                    payload = json.dumps(data["observation"], allow_nan=False)
                    observations.execute("BEGIN IMMEDIATE")
                    try:
                        obs_id=observations.execute("INSERT INTO worker_observation_history(worker,received,payload) VALUES (?,?,?)",(worker,received,payload)).lastrowid
                        try:
                            alignment=align(observations,worker,data["observation"],received)
                        except sqlite3.Error:
                            alignment={"worker":worker,"status":"archive_unavailable","execution_enabled":False}
                        observations.execute("INSERT INTO observation_alignment VALUES (?,?,?,?)",(obs_id,worker,alignment["status"],json.dumps(alignment,allow_nan=False)))
                        observations.execute("INSERT INTO worker_observations VALUES (?,?,1,?) ON CONFLICT(worker) DO UPDATE SET received=excluded.received,count=count+1,payload=excluded.payload",(worker,received,payload))
                        observations.execute("COMMIT")
                    except BaseException:
                        if observations.in_transaction:
                            observations.execute("ROLLBACK")
                        raise
                    print(json.dumps({"event":"PAPER_WORKER_CONNECTED","worker":worker,"received":received,"observation_event":data["observation"].get("event","snapshot")}),flush=True)
                    print(json.dumps(dict(alignment,event="PAPER_OBSERVATION_ALIGNMENT",observation_id=obs_id)),flush=True)
                    diagnostic=classify(worker,data["observation"],received)
                    if diagnostic["status"]!="unsupported_signal":
                        print(json.dumps(dict(diagnostic,observation_event=diagnostic["event"],event="PAPER_SIGNAL_CLASSIFIED")),flush=True)
                    return self.send_json(200, {"received":True,"worker":worker})
                # Only trusted adapters may supply verified exchange quote provenance.
                executed = bridge.execute(data["intent"], data["quote"], time.time())
                result = {"executed":executed,"worker":data["intent"]["worker"]}
                print(json.dumps({"event":"PAPER_FILL" if executed else "PAPER_NO_FILL",**result}),flush=True)
                return self.send_json(200,result)
            except (ValueError, KeyError, TypeError, ArithmeticError, sqlite3.Error) as exc:
                print(json.dumps({"event":"PAPER_REJECT","reason":str(exc),"kind":type(exc).__name__,"sqlite_error":getattr(exc,"sqlite_errorname",None)}),flush=True)
                return self.send_json(422, {"error":str(exc)})
        def log_message(self, *_):
            pass
    # Railway private networking supports IPv6; use dual-stack listener.
    import socket
    class Server(HTTPServer):
        address_family = socket.AF_INET6
        def server_bind(self):
            self.socket.setsockopt(socket.IPPROTO_IPV6, socket.IPV6_V6ONLY, 0)
            super().server_bind()
    server = Server(("::",int(os.environ.get("PORT","8080"))),Handler)
    print(json.dumps({"event":"PAPER_SERVICE_READY","session":session,"start":start,"workers":bridge.report()}),flush=True)
    if os.environ.get("PAPER_MARKET_DATA_URL"):
        threading.Thread(target=monitor_market_data,args=(os.environ["PAPER_MARKET_DATA_URL"],path),daemon=True).start()
    from paper_official_settlement import monitor
    threading.Thread(target=monitor,args=(path,session,start),daemon=True).start()
    try:
        server.serve_forever()
    finally:
        bridge.close()
        observations.close()
        server.server_close()

if __name__ == "__main__":
    main()
