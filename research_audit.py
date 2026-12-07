"""Read-only audit of V6 research data. Run with DATABASE_URL configured."""
import os
import psycopg

QUERIES = {
    "Recorded signal reasons (snapshot counts, not independent forecasts)": """
        SELECT signal, reason, count(*) FROM v6_signals
        GROUP BY signal, reason ORDER BY count(*) DESC
    """,
    "Input availability": """
        SELECT count(*) AS snapshots, count(probability) AS probability_present,
        count(momentum) AS momentum_present, count(buy_share) AS flow_present,
        count(ask) AS quote_present FROM v6_signals
    """,
    "Settlement performance by remaining time (one snapshot per contract per band)": """
        WITH s AS (
          SELECT s.*, CASE
            WHEN extract(epoch FROM (s.close_time-s.recorded)) >= 600 THEN '10-15m'
            WHEN extract(epoch FROM (s.close_time-s.recorded)) >= 300 THEN '5-10m'
            WHEN extract(epoch FROM (s.close_time-s.recorded)) >= 60 THEN '1-5m'
            ELSE '0-1m' END AS band
          FROM v6_signals s WHERE probability BETWEEN 0 AND 1
          AND recorded < close_time AND recorded >= close_time - interval '15 minutes'
        ), picked AS (
          SELECT DISTINCT ON (ticker,band) * FROM s
          ORDER BY ticker,band,recorded,id
        )
        SELECT band, count(*) AS resolved,
          avg(((p.probability>=0.5)=(c.actual=1))::int) AS accuracy,
          avg(power(p.probability-c.actual,2)) AS brier,
          avg(((p.spot>=p.strike)=(c.actual=1))::int) AS spot_baseline,
          avg((p.signal<>'YELLOW')::int) AS signal_coverage
        FROM picked p JOIN cloud_contracts c USING(ticker)
        WHERE c.actual IN (0,1) GROUP BY band ORDER BY band
    """,
}
def main():
    with psycopg.connect(os.environ["DATABASE_URL"], connect_timeout=10) as db:
        db.execute("SET TRANSACTION READ ONLY")
        db.execute("SET LOCAL statement_timeout = '30s'")
        for title, query in QUERIES.items():
            print("\\n" + title)
            cur = db.execute(query)
            print(" | ".join(c.name for c in cur.description))
            for row in cur:
                print(" | ".join(str(x) for x in row))

if __name__ == "__main__":
    main()
