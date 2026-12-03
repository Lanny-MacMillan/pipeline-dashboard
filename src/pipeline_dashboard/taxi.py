"""NYC taxi pipeline: monthly TLC trip files -> cleaned daily aggregates.

Incremental: only months not already processed are downloaded. Each raw file is
millions of rows; DuckDB cleans and aggregates it, and only the small daily
table plus a per-month cleaning report are kept.
"""

import tempfile
from datetime import date, timedelta
from pathlib import Path

import duckdb
import pandas as pd
import requests

from . import checks
from .config import DATA_DIR, TAXI_MONTHS
from .io import http_session, read_parquet, write_parquet

FILE_URL = "https://d37ci6vzurychx.cloudfront.net/trip-data/yellow_tripdata_{month}.parquet"
SOURCE = "NYC Taxi & Limousine Commission yellow taxi trip records"
DAILY_OUTPUT = DATA_DIR / "taxi_daily.parquet"
CLEANING_OUTPUT = DATA_DIR / "taxi_cleaning.parquet"

# How far back to look for the newest published file (TLC publishes ~2 months late).
MAX_PUBLISH_LAG_MONTHS = 6

# Each raw row gets the FIRST reason that applies, or 'kept'. Order matters.
CLEAN_SQL = """
WITH raw AS (
    SELECT
        tpep_pickup_datetime  AS pickup,
        tpep_dropoff_datetime AS dropoff,
        trip_distance         AS distance,
        fare_amount           AS fare,
        tip_amount            AS tip,
        total_amount          AS total,
        payment_type
    FROM read_parquet($path)
),
labeled AS (
    SELECT *,
        CASE
            WHEN pickup IS NULL OR dropoff IS NULL               THEN 'missing_timestamp'
            WHEN pickup < $start OR pickup >= $end               THEN 'outside_month'
            WHEN dropoff <= pickup                               THEN 'dropoff_before_pickup'
            WHEN dropoff - pickup > INTERVAL 6 HOUR              THEN 'trip_over_6_hours'
            WHEN distance IS NULL OR distance <= 0               THEN 'zero_distance'
            WHEN distance > 100                                  THEN 'distance_over_100_miles'
            WHEN fare IS NULL OR fare <= 0                       THEN 'non_positive_fare'
            WHEN fare > 500                                      THEN 'fare_over_500'
            WHEN total IS NULL OR total <= 0                     THEN 'non_positive_total'
            ELSE 'kept'
        END AS reason
    FROM raw
)
SELECT * FROM labeled
"""

DAILY_SQL = """
SELECT
    CAST(pickup AS DATE)                                       AS date,
    COUNT(*)                                                   AS trips,
    ROUND(AVG(fare), 2)                                        AS avg_fare,
    ROUND(AVG(distance), 2)                                    AS avg_distance_mi,
    ROUND(AVG(EPOCH(dropoff - pickup)) / 60, 1)                AS avg_duration_min,
    -- Tips are only recorded for card payments (payment_type 1).
    ROUND(AVG(CASE WHEN payment_type = 1 THEN tip / fare * 100 END), 1) AS avg_tip_pct,
    ROUND(SUM(total), 0)                                       AS revenue
FROM trips
WHERE reason = 'kept'
GROUP BY 1
ORDER BY 1
"""

CLEANING_SQL = "SELECT reason, COUNT(*) AS rows FROM trips GROUP BY 1 ORDER BY 2 DESC"


def month_start(month: str) -> date:
    return date.fromisoformat(f"{month}-01")


def next_month(d: date) -> date:
    return (d.replace(day=28) + timedelta(days=4)).replace(day=1)


def previous_month(d: date) -> date:
    return (d.replace(day=1) - timedelta(days=1)).replace(day=1)


def latest_published_month(session: requests.Session, today: date | None = None) -> date:
    candidate = previous_month(today or date.today())
    for _ in range(MAX_PUBLISH_LAG_MONTHS):
        response = session.head(FILE_URL.format(month=f"{candidate:%Y-%m}"), timeout=30)
        if response.status_code == 200:
            return candidate
        candidate = previous_month(candidate)
    raise RuntimeError(f"No taxi file published in the last {MAX_PUBLISH_LAG_MONTHS} months")


def target_months(latest: date, count: int = TAXI_MONTHS) -> list[str]:
    months, current = [], latest
    for _ in range(count):
        months.append(f"{current:%Y-%m}")
        current = previous_month(current)
    return sorted(months)


def download(month: str, dest: Path, session: requests.Session) -> Path:
    with session.get(FILE_URL.format(month=month), stream=True, timeout=300) as response:
        response.raise_for_status()
        with open(dest, "wb") as f:
            f.writelines(response.iter_content(chunk_size=1 << 20))
    return dest


def process_file(path: Path, month: str) -> tuple[pd.DataFrame, pd.DataFrame]:
    """Clean one month of raw trips. Returns (daily aggregates, cleaning report)."""
    start = month_start(month)
    con = duckdb.connect()
    con.execute(
        f"CREATE TEMP TABLE trips AS {CLEAN_SQL}",
        {"path": str(path), "start": start, "end": next_month(start)},
    )
    daily = con.execute(DAILY_SQL).df()
    cleaning = con.execute(CLEANING_SQL).df()
    con.close()

    daily["date"] = pd.to_datetime(daily["date"])
    daily["month"] = month
    cleaning.insert(0, "month", month)
    cleaning["rows"] = cleaning["rows"].astype("int64")
    return daily, cleaning


def validate(daily: pd.DataFrame, cleaning: pd.DataFrame) -> list[checks.CheckResult]:
    totals = cleaning.groupby("month")["rows"].sum()
    kept = cleaning[cleaning["reason"] == "kept"].groupby("month")["rows"].sum()
    kept_share = (kept / totals).fillna(0)
    worst = kept_share.min() if len(kept_share) else 0
    return checks.enforce(
        [
            checks.not_empty(daily),
            checks.no_nulls(daily, ["date", "trips", "avg_fare", "avg_distance_mi", "revenue"]),
            checks.unique(daily, ["date"]),
            checks.in_range(daily, "trips", 1_000, 500_000),
            checks.in_range(daily, "avg_fare", 3, 200),
            checks.in_range(daily, "avg_distance_mi", 0.1, 50),
            checks.in_range(daily, "avg_tip_pct", 0, 100),
            checks.no_date_gaps(daily, "date"),
            checks.custom(
                "kept_share",
                worst >= 0.85,
                f"worst month kept {worst:.1%} of raw rows (limit 85%)",
            ),
        ]
    )


def run(session: requests.Session | None = None) -> dict:
    session = session or http_session()
    months = target_months(latest_published_month(session))

    daily = read_parquet(DAILY_OUTPUT)
    cleaning = read_parquet(CLEANING_OUTPUT)
    done = set(cleaning["month"]) if cleaning is not None else set()
    todo = [m for m in months if m not in done]

    new_daily, new_cleaning = [], []
    with tempfile.TemporaryDirectory() as tmp:
        for month in todo:
            path = download(month, Path(tmp) / f"{month}.parquet", session)
            d, c = process_file(path, month)
            path.unlink()
            new_daily.append(d)
            new_cleaning.append(c)

    daily = pd.concat([f for f in [daily, *new_daily] if f is not None], ignore_index=True)
    cleaning = pd.concat([f for f in [cleaning, *new_cleaning] if f is not None], ignore_index=True)

    # Keep only the rolling window of months.
    daily = daily[daily["month"].isin(months)].sort_values("date").reset_index(drop=True)
    cleaning = cleaning[cleaning["month"].isin(months)].sort_values(
        ["month", "rows"], ascending=[True, False]
    )
    cleaning = cleaning.reset_index(drop=True)

    results = validate(daily, cleaning)
    write_parquet(daily, DAILY_OUTPUT)
    write_parquet(cleaning, CLEANING_OUTPUT)
    return {
        "rows": len(daily),
        "raw_rows": int(cleaning["rows"].sum()),
        "months_processed_this_run": todo,
        "source": SOURCE,
        "covers": f"{months[0]} to {months[-1]}",
        "checks": [r.to_dict() for r in results],
    }
