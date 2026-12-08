import os
import time
import logging
import threading
import pickle
import json

import numpy as np
import pandas as pd
import requests
import psycopg

from v8_train import candidates, market_features, evaluate
from v8_candles import candle_features

VERSION = "v8.2"
URL = "https://api.exchange.coinbase.com/products/BTC-USD/candles"

TIMEFRAMES = {
    "1M": 60,
    "5M": 300,
    "15M": 900,
    "1H": 3600,
    "24H": 86400,
}

HISTORY_CANDLES = 3000
TRAIN_INTERVAL = 21600
REQUEST_LOCK = threading.Lock()

logging.basicConfig(
    level=logging.INFO,
    format="%(asctime)s %(levelname)s %(message)s"
)


def connect():
    return psycopg.connect(
        os.environ["DATABASE_URL"],
        connect_timeout=10
    )


def init():
    with connect() as db:
        db.execute("""
            CREATE TABLE IF NOT EXISTS v82_forecasts (
                version TEXT NOT NULL,
                timeframe TEXT NOT NULL,
                boundary TIMESTAMPTZ NOT NULL,
                expiry TIMESTAMPTZ NOT NULL,
                model TEXT NOT NULL,
                recorded TIMESTAMPTZ NOT NULL
                    DEFAULT clock_timestamp(),
                reference DOUBLE PRECISION NOT NULL,
                probability DOUBLE PRECISION NOT NULL
                    CHECK (probability BETWEEN 0 AND 1),
                actual INTEGER,
                resolved TIMESTAMPTZ,
                PRIMARY KEY (
                    version, timeframe, boundary, model
                )
            )
        """)

        db.execute("""
            CREATE TABLE IF NOT EXISTS v82_training_runs (
                version TEXT NOT NULL,
                timeframe TEXT NOT NULL,
                boundary TIMESTAMPTZ NOT NULL,
                samples INTEGER NOT NULL,
                metrics JSONB NOT NULL,
                recorded TIMESTAMPTZ DEFAULT now(),
                PRIMARY KEY (
                    version, timeframe, boundary
                )
            )
        """)

        db.execute("""
            CREATE TABLE IF NOT EXISTS v82_model_artifacts (
                version TEXT NOT NULL,
                timeframe TEXT NOT NULL,
                trained TIMESTAMPTZ NOT NULL,
                artifact BYTEA NOT NULL,
                PRIMARY KEY (version, timeframe)
            )
        """)


def fetch_candles(seconds, start, end):
    for attempt in range(6):
        try:
            with REQUEST_LOCK:
                time.sleep(0.5)
                response = requests.get(
                    URL,
                    params={
                        "granularity": seconds,
                        "start": start.isoformat(),
                        "end": end.isoformat()
                    },
                    timeout=25
                )

            response.raise_for_status()
            rows = response.json()

            if not isinstance(rows, list):
                raise ValueError("Invalid candle response")

            return rows

        except (requests.RequestException, ValueError):
            if attempt == 5:
                raise

            time.sleep(min(60, 2 ** (attempt + 1)))


def history(seconds, boundary, cache):
    step = pd.Timedelta(seconds=seconds)
    start = boundary - HISTORY_CANDLES * step

    wanted = pd.date_range(
        start,
        boundary - step,
        freq=step
    )

    for t in list(cache):
        if t < start or t >= boundary:
            del cache[t]

    missing = [t for t in wanted if t not in cache]

    while missing:
        first = missing[0]
        stop = min(first + 280 * step, boundary)

        rows = fetch_candles(seconds, first, stop)

        for row in rows:
            if isinstance(row, list) and len(row) == 6:
                t = pd.to_datetime(
                    row[0], unit="s", utc=True
                )

                if start <= t < boundary:
                    cache[t] = row[1:]

        missing = [t for t in missing if t >= stop]

    d = pd.DataFrame.from_dict(
        cache,
        orient="index",
        columns=["low", "high", "open", "close", "volume"]
    ).reindex(wanted)

    d = d.astype(float)

    if d.close.notna().mean() < 0.95:
        raise RuntimeError("Insufficient candle coverage")

    if pd.isna(d.close.iloc[-1]):
        raise RuntimeError("Latest closed candle missing")

    return d


def features(d):
    return market_features(d).join(
        candle_features(d)
    ).replace([np.inf, -np.inf], np.nan)


def train(d, timeframe, boundary):
    x = features(d)
    future = d.close.shift(-1)

    valid = (
        x.notna().all(axis=1)
        & future.notna()
        & d.close.notna()
    )

    X = x.loc[valid]
    y = (future > d.close).loc[valid].astype(int)

    if len(X) < 500 or y.nunique() < 2:
        raise ValueError("Insufficient training samples")

    _, scores = evaluate(d)

    models = {}

    for name, model in candidates().items():
        models[name] = model.fit(X, y)

    artifact = (
        models,
        list(X.columns),
        float(y.mean())
    )

    with connect() as db:
        db.execute("""
            INSERT INTO v82_training_runs
            (version, timeframe, boundary, samples, metrics)
            VALUES (%s, %s, %s, %s, %s::jsonb)
            ON CONFLICT DO NOTHING
        """, (
            VERSION,
            timeframe,
            boundary.to_pydatetime(),
            len(X),
            json.dumps(scores)
        ))

        db.execute("""
            INSERT INTO v82_model_artifacts
            (version, timeframe, trained, artifact)
            VALUES (%s, %s, %s, %s)
            ON CONFLICT (version, timeframe)
            DO UPDATE SET
                trained = EXCLUDED.trained,
                artifact = EXCLUDED.artifact
        """, (
            VERSION,
            timeframe,
            boundary.to_pydatetime(),
            pickle.dumps(artifact)
        ))

    logging.info(
        "V8.2 %s TRAINED: %s samples, %s models",
        timeframe, len(X), len(models)
    )

    return artifact


def load_artifact(timeframe):
    with connect() as db:
        row = db.execute("""
            SELECT trained, artifact
            FROM v82_model_artifacts
            WHERE version = %s AND timeframe = %s
        """, (VERSION, timeframe)).fetchone()

    if row:
        try:
            return pd.Timestamp(row[0]), pickle.loads(row[1])
        except Exception:
            logging.exception("Artifact load failed")

    return None, None


def resolve(d, timeframe, seconds):
    step = pd.Timedelta(seconds=seconds)

    with connect() as db:
        pending = db.execute("""
            SELECT DISTINCT boundary
            FROM v82_forecasts
            WHERE version = %s
              AND timeframe = %s
              AND actual IS NULL
              AND expiry <= now()
        """, (VERSION, timeframe)).fetchall()

        for (boundary,) in pending:
            b = pd.Timestamp(boundary)

            if b not in d.index:
                continue

            close = d.loc[b, "close"]

            if pd.isna(close):
                continue

            db.execute("""
                UPDATE v82_forecasts
                SET actual = CASE
                    WHEN %s > reference THEN 1
                    ELSE 0
                END,
                resolved = now()
                WHERE version = %s
                  AND timeframe = %s
                  AND boundary = %s
                  AND actual IS NULL
            """, (
                float(close),
                VERSION,
                timeframe,
                b.to_pydatetime()
            ))

        logging.info(
            "V8.2 %s settlement check complete",
            timeframe
        )


def forecast(d, timeframe, seconds, boundary, artifact):
    step = pd.Timedelta(seconds=seconds)

    if d.index[-1] != boundary - step:
        return

    models, columns, base = artifact

    x = features(d).iloc[[-1]][columns]

    if not x.notna().all(axis=None):
        return

    probabilities = {
        name: float(model.predict_proba(x)[0, 1])
        for name, model in models.items()
    }

    probabilities["equal_ensemble"] = float(
        np.mean(list(probabilities.values()))
    )

    probabilities["historical_rate"] = base
    probabilities["coin_flip"] = 0.5

    if not all(
        np.isfinite(p) and 0 <= p <= 1
        for p in probabilities.values()
    ):
        return

    expiry = boundary + step

    grace = min(120, max(10, seconds // 5))
    deadline = boundary + pd.Timedelta(seconds=grace)

    with connect() as db:
        for name, probability in probabilities.items():
            db.execute("""
                INSERT INTO v82_forecasts (
                    version, timeframe, boundary,
                    expiry, model, reference, probability
                )
                SELECT %s, %s, %s, %s, %s, %s, %s
                WHERE clock_timestamp() < %s
                ON CONFLICT DO NOTHING
            """, (
                VERSION,
                timeframe,
                boundary.to_pydatetime(),
                expiry.to_pydatetime(),
                name,
                float(d.close.iloc[-1]),
                probability,
                deadline.to_pydatetime()
            ))

        count = db.execute("""
            SELECT COUNT(*)
            FROM v82_forecasts
            WHERE version = %s
              AND timeframe = %s
              AND boundary = %s
        """, (
            VERSION,
            timeframe,
            boundary.to_pydatetime()
        )).fetchone()[0]

    logging.info(
        "V8.2 %s boundary %s: %s recorded forecasts",
        timeframe, boundary, count
    )


def run_timeframe(timeframe, seconds):
    cache = {}
    trained = None
    artifact = None
    last = None
    training_thread = None
    state_lock = threading.Lock()

    def background_train(data, boundary):
        nonlocal artifact, trained

        try:
            new_artifact = train(
                data, timeframe, boundary
            )

            with state_lock:
                artifact = new_artifact
                trained = boundary

        except Exception:
            logging.exception(
                "V8.2 %s training failed", timeframe
            )

    while True:
        try:
            if artifact is None and training_thread is None:
                trained, artifact = load_artifact(timeframe)

            boundary = pd.Timestamp.now(
                tz="UTC"
            ).floor(f"{seconds}s")

            if boundary != last:
                d = history(seconds, boundary, cache)

                resolve(d, timeframe, seconds)

                with state_lock:
                    current_artifact = artifact
                    current_trained = trained

                if current_artifact is not None:
                    forecast(
                        d, timeframe, seconds,
                        boundary, current_artifact
                    )

                needs_training = (
                    current_artifact is None
                    or current_trained is None
                    or (
                        boundary - current_trained
                    ).total_seconds() >= TRAIN_INTERVAL
                )

                if needs_training and (
                    training_thread is None
                    or not training_thread.is_alive()
                ):
                    training_thread = threading.Thread(
                        target=background_train,
                        args=(d.copy(), boundary),
                        daemon=True
                    )
                    training_thread.start()

                last = boundary

            time.sleep(2)

        except Exception:
            logging.exception(
                "V8.2 %s cycle failed", timeframe
            )
            time.sleep(10)


def main():
    init()

    logging.info("V8.2 MULTI-TIMEFRAME ENGINE STARTING")

    threads = []

    for timeframe, seconds in TIMEFRAMES.items():
        thread = threading.Thread(
            target=run_timeframe,
            args=(timeframe, seconds),
            daemon=True
        )

        thread.start()
        threads.append(thread)

        logging.info(
            "V8.2 %s worker started", timeframe
        )

        time.sleep(3)

    for thread in threads:
        thread.join()


if __name__ == "__main__":
    main()
