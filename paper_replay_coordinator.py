"""Offline replay coordinator for independent hypothetical accounts.
Consumes explicit, externally supplied synthetic fill records, never orders.
"""
import json
import sqlite3
from math import isfinite
from decimal import Decimal
from paper_competition_ledger import Account

WORKERS = ("kalshi-entry-exit-shadow", "v8-indicator-only-shadow",
           "v8-trend-fusion-shadow", "kalshi-trend-shadow", "v8-whale-shadow")

class Replay:
    def __init__(self, path, session, start):
        if not isinstance(session, str) or not session.strip():
            raise ValueError("invalid session")
        if isinstance(start, bool) or not isinstance(start, (int, float)) or not isfinite(start) or start < 0:
            raise ValueError("invalid session start")
        self.db = sqlite3.connect(path, isolation_level=None)
        self.db.execute("CREATE TABLE IF NOT EXISTS sessions (id TEXT PRIMARY KEY, start REAL NOT NULL)")
        self.db.execute("CREATE TABLE IF NOT EXISTS events (session TEXT, id TEXT, payload TEXT NOT NULL, PRIMARY KEY(session,id))")
        self.session = session
        self.start = start
        self.db.execute("INSERT OR IGNORE INTO sessions VALUES (?,?)", (session,start))
        if self.db.execute("SELECT start FROM sessions WHERE id=?", (session,)).fetchone()[0] != start:
            self.db.close()
            raise ValueError("session start mismatch")

    def _accounts(self):
        accounts = {name: Account(name) for name in WORKERS}
        for (payload,) in self.db.execute("SELECT payload FROM events WHERE session=? ORDER BY rowid", (self.session,)):
            self._apply(accounts, json.loads(payload))
        return accounts

    def _apply(self, accounts, event):
        if not isinstance(event, dict) or event.get("worker") not in accounts:
            raise ValueError("unknown worker")
        account = accounts[event["worker"]]
        if event["type"] == "settlement":
            ticker, result, now = event["ticker"], event["result"], event["timestamp"]
            if not isinstance(ticker,str) or not ticker or result not in ("yes","no") or isinstance(now,bool) or not isinstance(now,(int,float)) or not isfinite(now):
                raise ValueError("invalid settlement")
            if account.journal and now < account.journal[-1]["timestamp"]:
                raise ValueError("out of order settlement")
            if any(j.get("ticker")==ticker and "result" in j for j in account.journal):
                raise ValueError("already settled")
            if not any(q for (t,s),q in account.positions.items() if t==ticker):
                raise ValueError("no open position")
            closes=[j["closes"] for j in account.journal if j.get("ticker")==ticker and "closes" in j]
            if not closes or now<max(closes):
                raise ValueError("premature settlement")
            account.settle(ticker,result)
            account.journal[-1]["timestamp"]=now
            return
        if event["type"] != "synthetic_fill":
            raise ValueError("only explicit synthetic fills supported")
        if not isinstance(event.get("fill"), dict):
            raise ValueError("invalid fill record")
        args = dict(event["fill"])
        for key in ("now", "opens", "closes", "quote_time"):
            value = args.get(key)
            if isinstance(value, bool) or not isinstance(value, (int, float)) or not isfinite(value) or value < 0:
                raise ValueError("invalid timestamp")
        if account.journal and args["now"] < account.journal[-1]["timestamp"]:
            raise ValueError("out of order fill")
        if "start" in args:
            raise ValueError("session start is fixed")
        if any(j.get("ticker")==args.get("ticker") and "result" in j for j in account.journal):
            raise ValueError("contract already settled")
        account.fill(start=self.start, **args)
        account.journal[-1]["closes"]=args["closes"]

    def append(self, event_id, event):
        if not isinstance(event_id, str) or not event_id.strip():
            raise ValueError("invalid event id")
        payload = json.dumps(event, sort_keys=True, allow_nan=False)
        self.db.execute("BEGIN IMMEDIATE")
        try:
            old = self.db.execute("SELECT payload FROM events WHERE session=? AND id=?", (self.session,event_id)).fetchone()
            if old:
                if old[0] != payload:
                    raise ValueError("conflicting event id")
                self.db.execute("COMMIT")
                return False
            accounts = self._accounts()
            self._apply(accounts,event)
            self.db.execute("INSERT INTO events VALUES (?,?,?)",(self.session,event_id,payload))
            self.db.execute("COMMIT")
            return True
        except BaseException:
            self.db.execute("ROLLBACK")
            raise

    def snapshot(self):
        return {name: {"cash":str(a.cash), "positions":[{"ticker":k[0],"side":k[1],"qty":str(v)} for k,v in a.positions.items() if v], "journal":a.journal}
                for name,a in self._accounts().items()}

    def performance(self):
        """Report closed-position P/L only; never assume missing marks are zero."""
        report = {}
        for name, account in self._accounts().items():
            fills = sum("action" in j for j in account.journal)
            open_positions = sum(1 for qty in account.positions.values() if qty)
            net = account.cash - Decimal("250") if fills and not open_positions else None
            report[name] = {
                "starting_cash": "250",
                "cash": str(account.cash),
                "fills": fills,
                "open_positions": open_positions,
                "net_pnl": str(net) if net is not None else None,
                "return_pct": str(net / Decimal("250") * 100) if net is not None else None,
                "status": "no_fill_evidence" if not fills else "open_positions_unvalued" if open_positions else "closed_positions",
            }
        return report

    def close(self):
        self.db.close()
