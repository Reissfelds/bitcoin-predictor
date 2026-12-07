"""Isolated V8 research: historical benchmarks and forward directional forecasts."""
import os,time,logging,json,pickle
import numpy as np
import pandas as pd
import psycopg
from worker import history
from v8_train import evaluate, candidates, market_features
from v8_candles import candle_features
logging.basicConfig(level=logging.INFO)
STEP=pd.Timedelta(minutes=15)
VERSION="v8.1"
def connect():
    return psycopg.connect(os.environ["DATABASE_URL"],connect_timeout=10)
def init():
    with connect() as db:
        db.execute("""CREATE TABLE IF NOT EXISTS v8_training_runs
          (boundary timestamptz PRIMARY KEY, recorded timestamptz NOT NULL DEFAULT now(), metrics jsonb NOT NULL)""")
        db.execute("""CREATE TABLE IF NOT EXISTS v8_model_artifacts
          (version text PRIMARY KEY, boundary timestamptz NOT NULL, artifact bytea NOT NULL)""")
        db.execute("""CREATE TABLE IF NOT EXISTS v8_shadow_forecasts
          (version text NOT NULL, boundary timestamptz NOT NULL, model text NOT NULL,
           recorded timestamptz NOT NULL DEFAULT clock_timestamp(), reference double precision NOT NULL,
           probability double precision NOT NULL CHECK(probability BETWEEN 0 AND 1),
           actual integer, resolved timestamptz, PRIMARY KEY(version,boundary,model))""")
def features(d):
    return market_features(d).join(candle_features(d))
def train(d,boundary):
    _,scores=evaluate(d)
    x=features(d); future=d.close.shift(-1)
    valid=x.notna().all(axis=1)&future.notna()&d.close.notna()
    y=(future>d.close).loc[valid].astype(int)
    models={k:m.fit(x.loc[valid],y) for k,m in candidates().items()}
    artifact=(models,list(x.columns),float(y.mean()))
    with connect() as db:
        db.execute("INSERT INTO v8_training_runs(boundary,metrics) VALUES (%s,%s::jsonb) ON CONFLICT(boundary) DO UPDATE SET metrics=excluded.metrics,recorded=now()", (boundary.to_pydatetime(),json.dumps(scores)))
        db.execute("INSERT INTO v8_model_artifacts VALUES (%s,%s,%s) ON CONFLICT(version) DO UPDATE SET boundary=excluded.boundary,artifact=excluded.artifact",(VERSION,boundary.to_pydatetime(),pickle.dumps(artifact)))
    logging.info("V8 directional benchmark completed: %s",json.dumps(scores))
    return artifact
def resolve(d):
    with connect() as db:
        for (b,) in db.execute("SELECT DISTINCT boundary FROM v8_shadow_forecasts WHERE version=%s AND actual IS NULL",(VERSION,)).fetchall():
            if b in d.index and pd.notna(d.loc[b,"close"]):
                db.execute("UPDATE v8_shadow_forecasts SET actual=CASE WHEN %s>reference THEN 1 ELSE 0 END,resolved=now() WHERE version=%s AND boundary=%s AND actual IS NULL",(float(d.loc[b,"close"]),VERSION,b))
def forecast(d,boundary,artifact):
    models,cols,base=artifact
    x=features(d).iloc[[-1]][cols]
    if not x.notna().all(axis=None): return
    p={k:float(m.predict_proba(x)[0,1]) for k,m in models.items()}
    p["equal_ensemble"]=float(np.mean(list(p.values())))
    p["historical_rate"]=base
    p["coin_flip"]=.5
    if not all(np.isfinite(q) and 0<=q<=1 for q in p.values()): return
    with connect() as db:
        # Use database clock; skip late forecasts rather than backfill them.
        for k,q in p.items():
            db.execute("""INSERT INTO v8_shadow_forecasts(version,boundary,model,reference,probability)
              SELECT %s,%s,%s,%s,%s WHERE clock_timestamp()<%s
              ON CONFLICT DO NOTHING""",(VERSION,boundary.to_pydatetime(),k,float(d.close.iloc[-1]),q,(boundary+pd.Timedelta(seconds=120)).to_pydatetime()))
        n=db.execute("SELECT count(*) FROM v8_shadow_forecasts WHERE version=%s AND boundary=%s",(VERSION,boundary.to_pydatetime())).fetchone()[0]
    logging.info("V8 shadow boundary %s: %s recorded forecasts",boundary,n)
def main():
    interval=max(3600,int(os.getenv("V8_TRAIN_INTERVAL","21600")))
    artifact=None; trained=None; last=None
    while True:
        try:
            init()
            if artifact is None:
                with connect() as db:
                    row=db.execute("SELECT boundary,artifact FROM v8_model_artifacts WHERE version=%s",(VERSION,)).fetchone()
                if row:
                    try: trained,artifact=row[0],pickle.loads(row[1])
                    except Exception: logging.exception("V8 artifact incompatible; retraining")
            boundary=pd.Timestamp.now(tz="UTC").floor("15min")
            if boundary!=last:
                d=history(90,boundary)
                resolve(d)
                if artifact is None or trained is None or (boundary-trained).total_seconds()>=interval:
                    artifact=train(d,boundary); trained=boundary
                forecast(d,boundary,artifact)
                last=boundary
            time.sleep(15)
        except Exception:
            logging.exception("V8 cycle failed; retrying in 60 seconds")
            time.sleep(60)
if __name__=="__main__": main()
