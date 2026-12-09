"""Private paper-only execution service; never submits exchange orders."""
import os, json, time, hmac, sqlite3
from http.server import HTTPServer, BaseHTTPRequestHandler
from paper_execution_bridge import ExecutionBridge
from paper_live_observation_link import inspect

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
            if self.path == "/health":
                return self.send_json(200, {"status":"ok","mode":"paper_only"})
            if not (self.authorized() or (os.environ.get("PAPER_READ_TOKEN") and hmac.compare_digest(self.headers.get("Authorization",""), "Bearer " + os.environ["PAPER_READ_TOKEN"]))):
                return self.send_json(401, {"error":"unauthorized"})
            if self.path == "/history":
                snapshot = bridge.replay.snapshot()
                return self.send_json(200, {"session":session,"workers":{w:{"journal":a["journal"][-200:]} for w,a in snapshot.items()}})
            if self.path == "/observation-history":
                rows = observations.execute("SELECT id,worker,received,payload FROM worker_observation_history ORDER BY id DESC LIMIT 200").fetchall()
                return self.send_json(200, {"mode":"read_only","observations":[dict(id=i,worker=w,received=t,observation=json.loads(p)) for i,w,t,p in reversed(rows)]})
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
                        observations.execute("INSERT INTO worker_observation_history(worker,received,payload) VALUES (?,?,?)",(worker,received,payload))
                        observations.execute("INSERT INTO worker_observations VALUES (?,?,1,?) ON CONFLICT(worker) DO UPDATE SET received=excluded.received,count=count+1,payload=excluded.payload",(worker,received,payload))
                        observations.execute("COMMIT")
                    except BaseException:
                        observations.execute("ROLLBACK")
                        raise
                    print(json.dumps({"event":"PAPER_WORKER_CONNECTED","worker":worker,"received":received,"observation_event":data["observation"].get("event","snapshot")}),flush=True)
                    return self.send_json(200, {"received":True,"worker":worker})
                # Only trusted adapters may supply verified exchange quote provenance.
                executed = bridge.execute(data["intent"], data["quote"], time.time())
                result = {"executed":executed,"worker":data["intent"]["worker"]}
                print(json.dumps({"event":"PAPER_FILL" if executed else "PAPER_NO_FILL",**result}),flush=True)
                return self.send_json(200,result)
            except (ValueError, KeyError, TypeError, ArithmeticError, sqlite3.Error) as exc:
                print(json.dumps({"event":"PAPER_REJECT","reason":str(exc)}),flush=True)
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
    try:
        server.serve_forever()
    finally:
        bridge.close()
        observations.close()
        server.server_close()

if __name__ == "__main__":
    main()
