"""Shadow training only. Never changes production signals."""
import os,time,logging,json
import pandas as pd
import psycopg
from worker import history
from v8_train import evaluate
logging.basicConfig(level=logging.INFO)
def run():
    boundary=pd.Timestamp.now(tz="UTC").floor("15min")
    d=history(90,boundary)
    if d.empty or d.index[-1]!=boundary-pd.Timedelta(minutes=15):
        raise RuntimeError("Latest closed candle unavailable")
    _,scores=evaluate(d)
    with psycopg.connect(os.environ["DATABASE_URL"],connect_timeout=10) as db:
        db.execute("""CREATE TABLE IF NOT EXISTS v8_training_runs
          (boundary timestamptz PRIMARY KEY, recorded timestamptz NOT NULL DEFAULT now(), metrics jsonb NOT NULL)""")
        db.execute("INSERT INTO v8_training_runs(boundary,metrics) VALUES (%s,%s::jsonb) ON CONFLICT(boundary) DO UPDATE SET metrics=excluded.metrics,recorded=now()", (boundary.to_pydatetime(),json.dumps(scores)))
    logging.info("V8 directional benchmark completed: %s",json.dumps(scores))
if __name__=="__main__":
    interval=max(3600,int(os.getenv("V8_TRAIN_INTERVAL","21600")))
    while True:
        try:
            run()
            time.sleep(interval)
        except Exception:
            logging.exception("V8 training failed; retrying in 300 seconds")
            time.sleep(300)
