"""Private paper-only execution service; never submits exchange orders."""
import os, json, time, hmac, sqlite3
from http.server import HTTPServer, BaseHTTPRequestHandler
from paper_execution_bridge import ExecutionBridge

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
            if not self.authorized():
                return self.send_json(401, {"error":"unauthorized"})
            if self.path == "/report":
                return self.send_json(200, {"session":session,"start":start,"workers":bridge.report()})
            return self.send_json(404, {"error":"not found"})
        def do_POST(self):
            if not self.authorized():
                return self.send_json(401, {"error":"unauthorized"})
            if self.path != "/execute":
                return self.send_json(404, {"error":"not found"})
            try:
                size = int(self.headers.get("Content-Length","0"))
                if not 0 < size <= 65536:
                    raise ValueError("invalid body length")
                data = json.loads(self.rfile.read(size))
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
        server.server_close()

if __name__ == "__main__":
    main()
