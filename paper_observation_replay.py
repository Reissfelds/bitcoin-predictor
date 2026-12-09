"""Offline worker observation replay. No network, orders, or trading decisions.
Records normalized observations separately from hypothetical account transactions.
"""
import json
import sqlite3
from worker_export_router import route
from paper_replay_coordinator import Replay, WORKERS

class ObservationReplay:
    def __init__(self, path, session, start):
        self.replay = Replay(path, session, start)
        self.db = self.replay.db
        self.session = session
        self.db.execute("CREATE TABLE IF NOT EXISTS observations (session TEXT, worker TEXT, id TEXT, payload TEXT NOT NULL, PRIMARY KEY(session,worker,id))")

    def ingest(self, worker, event_id, row):
        if worker not in WORKERS or not isinstance(event_id,str) or not event_id.strip():
            raise ValueError("invalid observation identity")
        record = route(worker,row)
        if record is None:
            return False
        payload = json.dumps(record,sort_keys=True,allow_nan=False)
        self.db.execute("BEGIN IMMEDIATE")
        try:
            previous = self.db.execute("SELECT payload FROM observations WHERE session=? AND worker=? AND id=?", (self.session,worker,event_id)).fetchone()
            if previous:
                if previous[0] != payload:
                    raise ValueError("conflicting observation")
                self.db.execute("COMMIT")
                return False
            self.db.execute("INSERT INTO observations VALUES (?,?,?,?)",(self.session,worker,event_id,payload))
            self.db.execute("COMMIT")
            return True
        except BaseException:
            self.db.execute("ROLLBACK")
            raise

    def report(self):
        counts = dict(self.db.execute("SELECT worker, count(*) FROM observations WHERE session=? GROUP BY worker",(self.session,)))
        return {w: {"observations":counts.get(w,0), "account":a} for w,a in self.replay.snapshot().items()}

    def close(self):
        self.replay.close()
