"""Read-only research API. Exposes public market/model data only."""
import os
from datetime import datetime, timezone
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from urllib.parse import urlsplit, parse_qs
import json
import psycopg
from psycopg.rows import dict_row

SIGNALS = "id, recorded, ticker, close_time, spot, strike, probability, signal, reason, ask, fee, edge, momentum, buy_share"
QUERIES = {
    "/api/live": "SELECT "+SIGNALS+" FROM v6_signals ORDER BY recorded DESC,id DESC LIMIT 1",
    "/api/prediction": "SELECT "+SIGNALS+" FROM v6_signals ORDER BY recorded DESC,id DESC LIMIT 1",
    "/api/diagnostics": "SELECT "+SIGNALS+" FROM v6_signals ORDER BY recorded DESC,id DESC LIMIT 1",
    "/api/history": "SELECT "+SIGNALS+" FROM v6_signals ORDER BY recorded DESC,id DESC LIMIT %s",
    "/api/kalshi": "SELECT ticker,recorded,close_time,strike,spot,probability,actual FROM cloud_contracts ORDER BY recorded DESC LIMIT %s",
    "/api/directional": "SELECT time,recorded,price,probability,actual FROM cloud_forecasts ORDER BY recorded DESC LIMIT %s",
}
ACCURACY = """WITH first_signal AS (
 SELECT DISTINCT ON (ticker) ticker, signal, probability, ask, fee
 FROM v6_signals WHERE ticker IS NOT NULL AND signal IN ('GREEN','RED')
 AND recorded < close_time AND ask IS NOT NULL ORDER BY ticker,recorded,id
), samples AS (
 SELECT 'directional' AS model, probability, actual, NULL::double precision AS pnl,
 (probability>=0.5)=(actual=1) AS correct FROM cloud_forecasts WHERE actual IN (0,1)
 UNION ALL SELECT 'kalshi_proxy',probability,actual,NULL,
 (probability>=0.5)=(actual=1) FROM cloud_contracts WHERE actual IN (0,1)
 UNION ALL SELECT 'v6_first_signal',s.probability,c.actual,
 ((s.signal='GREEN')=(c.actual=1))::int-s.ask-s.fee,
 (s.signal='GREEN')=(c.actual=1) FROM first_signal s JOIN cloud_contracts c USING(ticker)
 WHERE c.actual IN (0,1)
) SELECT model,count(*) AS resolved,avg(correct::int)::float AS accuracy,
 avg(power(probability-actual,2)) AS brier,sum(pnl) AS hypothetical_pnl
 FROM samples GROUP BY model ORDER BY model"""

def query(sql, params=()):
    url = os.environ.get("CLOUD_DATABASE_URL") or os.environ["DATABASE_URL"]
    with psycopg.connect(url, connect_timeout=5, row_factory=dict_row,
                         options="-c default_transaction_read_only=on -c statement_timeout=5000") as db:
        return db.execute(sql, params).fetchall()

def response(path, limit):
    now = datetime.now(timezone.utc)
    result = {"as_of": now.isoformat(), "model_version": "V6", "research_only": True}
    if path == "/api/health":
        rows = query("SELECT max(recorded) AS last_snapshot FROM v6_signals")
        stamp = rows[0]["last_snapshot"]
        age = (now-stamp).total_seconds() if stamp else None
        result.update(database="connected", last_snapshot=stamp, age_seconds=age,
                      worker_fresh=age is not None and 0<=age<40)
    elif path == "/api/accuracy":
        result.update(data=query(ACCURACY), note="All available resolved records; first qualifying signal per contract; hypothetical fills, fixed recorded fee, no slippage.")
    elif path in QUERIES:
        sql = QUERIES[path]
        rows = query(sql, (limit,) if "%s" in sql else ())
        result["data"] = rows
        if path in ("/api/live","/api/prediction","/api/diagnostics"):
            row = rows[0] if rows else None
            age = (now-row["recorded"]).total_seconds() if row else None
            fresh = bool(row and age is not None and 0<=age<40 and row["close_time"] and now<row["close_time"])
            result.update(fresh=fresh, age_seconds=age,
                          effective_signal=row["signal"] if fresh else "YELLOW",
                          probability_note="Uncalibrated probability of finishing above target")
    else:
        return 404, {"error":"not_found"}
    return 200, result

class Handler(BaseHTTPRequestHandler):
    def do_GET(self):
        parsed = urlsplit(self.path)
        try:
            limit = int(parse_qs(parsed.query).get("limit", ["100"])[0])
            if not 1<=limit<=1000: raise ValueError()
        except ValueError:
            return self.send_json(400, {"error":"limit must be 1 to 1000"})
        try:
            status, body = response(parsed.path, limit)
        except Exception:
            status, body = 503, {"error":"data_unavailable"}
        self.send_json(status, body)

    def send_json(self, status, body):
        payload = json.dumps(body, default=str, allow_nan=False).encode()
        self.send_response(status)
        self.send_header("Content-Type","application/json; charset=utf-8")
        self.send_header("Cache-Control","no-store")
        self.send_header("Content-Length",str(len(payload)))
        self.end_headers()
        self.wfile.write(payload)

if __name__ == "__main__":
    ThreadingHTTPServer(("0.0.0.0", int(os.environ.get("PORT","8080"))), Handler).serve_forever()
