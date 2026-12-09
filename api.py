"""Read-only research API. Exposes public market/model data only."""
import os
import hmac
from datetime import timedelta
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
        if parsed.path == "/api/research/forecasts":
            token = os.environ.get("RESEARCH_REPORT_TOKEN")
            if not token or not hmac.compare_digest(self.headers.get("Authorization", ""), "Bearer " + token):
                return self.send_json(401, {"error":"unauthorized"})
            try:
                args = parse_qs(parsed.query)
                start = datetime.fromisoformat(args["start"][0].replace("Z","+00:00"))
                end = datetime.fromisoformat(args["end"][0].replace("Z","+00:00"))
                if start.tzinfo is None or end.tzinfo is None or not timedelta(0) < end-start <= timedelta(days=7):
                    raise ValueError()
                dataset = args.get("dataset", ["v8"])[0]
                tables = {"v8":"v8_shadow_forecasts", "v82":"v82_forecasts"}
                table = tables[dataset]
                limit = int(args.get("limit", ["1000"])[0])
                offset = int(args.get("offset", ["0"])[0])
                if not 1 <= limit <= 5000 or not 0 <= offset <= 1000000:
                    raise ValueError()
            except (ValueError, KeyError, IndexError):
                return self.send_json(400, {"error":"valid UTC start/end, dataset, limit and offset required"})
            try:
                rows = query("SELECT * FROM " + table + " WHERE recorded >= %s AND recorded < %s ORDER BY recorded, boundary, model, version" + (", timeframe, expiry" if dataset == "v82" else "") + " LIMIT %s OFFSET %s", (start,end,limit+1,offset))
                return self.send_json(200, {"research_only":True,"dataset":dataset,"data":rows[:limit],"next_offset":offset+limit if len(rows)>limit else None})
            except Exception:
                return self.send_json(503, {"error":"data_unavailable"})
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

def research_log_loop():
    import time
    while True:
        try:
            for table in ("v8_shadow_forecasts", "v82_forecasts"):
                rows = query("SELECT model, count(*) AS forecasts, count(*) FILTER (WHERE actual IN (0,1)) AS resolved, avg(((probability>=0.5)=(actual=1))::int) FILTER (WHERE actual IN (0,1)) AS accuracy, avg(power(probability-actual,2)) FILTER (WHERE actual IN (0,1)) AS brier FROM " + table + " WHERE recorded >= now()-interval '24 hours' GROUP BY model ORDER BY model")
                print(json.dumps({"research_report":table,"window":"rolling_24h","as_of":datetime.now(timezone.utc),"data":rows},default=str),flush=True)
        except Exception:
            print("research_report unavailable",flush=True)
        time.sleep(900)

if __name__ == "__main__":
    import threading
    threading.Thread(target=research_log_loop, daemon=True).start()
    ThreadingHTTPServer(("0.0.0.0", int(os.environ.get("PORT","8080"))), Handler).serve_forever()
