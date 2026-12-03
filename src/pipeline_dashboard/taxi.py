"""NYC taxi pipeline: monthly TLC trip files -> cleaned daily aggregates.

Incremental: only months not already processed are downloaded. Each raw file is
millions of rows; DuckDB cleans and aggregates it, and only small aggregate tables
are kept: daily totals, trips by hour, trips by pickup zone, and a per-month
cleaning report.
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
HOURLY_OUTPUT = DATA_DIR / "taxi_hourly.parquet"
ZONES_OUTPUT = DATA_DIR / "taxi_zones.parquet"
ZONE_LOOKUP = Path(__file__).parent / "reference" / "taxi_zone_lookup.csv"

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
        payment_type,
        PULocationID          AS pickup_zone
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

# Sums rather than averages, so months and days can be combined later.
HOURLY_SQL = """
SELECT
    CAST(pickup AS DATE)  AS date,
    HOUR(pickup)          AS hour,
    COUNT(*)              AS trips,
    ROUND(SUM(fare), 2)   AS fare_sum
FROM trips
WHERE reason = 'kept'
GROUP BY 1, 2
ORDER BY 1, 2
"""

ZONES_SQL = """
SELECT pickup_zone AS location_id, COUNT(*) AS trips
FROM trips
WHERE reason = 'kept'
GROUP BY 1
ORDER BY 2 DESC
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


def zone_lookup() -> pd.DataFrame:
    zones = pd.read_csv(ZONE_LOOKUP)
    return zones.rename(
        columns={"LocationID": "location_id", "Borough": "borough", "Zone": "zone"}
    )[["location_id", "borough", "zone"]]


def process_file(path: Path, month: str) -> dict[str, pd.DataFrame]:
    """Clean one month of raw trips into daily, hourly, zone and cleaning tables."""
    start = month_start(month)
    con = duckdb.connect()
    con.execute(
        f"CREATE TEMP TABLE trips AS {CLEAN_SQL}",
        {"path": str(path), "start": start, "end": next_month(start)},
    )
    daily = con.execute(DAILY_SQL).df()
    hourly = con.execute(HOURLY_SQL).df()
    zones = con.execute(ZONES_SQL).df()
    cleaning = con.execute(CLEANING_SQL).df()
    con.close()

    daily["date"] = pd.to_datetime(daily["date"])
    daily["month"] = month
    hourly["date"] = pd.to_datetime(hourly["date"])
    hourly["hour"] = hourly["hour"].astype("int64")
    hourly["trips"] = hourly["trips"].astype("int64")
    hourly["month"] = month
    zones["location_id"] = zones["location_id"].astype("int64")
    zones["trips"] = zones["trips"].astype("int64")
    zones = zones.merge(zone_lookup(), on="location_id", how="left")
    zones[["borough", "zone"]] = zones[["borough", "zone"]].fillna("Unknown")
    zones.insert(0, "month", month)
    cleaning.insert(0, "month", month)
    cleaning["rows"] = cleaning["rows"].astype("int64")
    return {"daily": daily, "hourly": hourly, "zones": zones, "cleaning": cleaning}


def validate(
    daily: pd.DataFrame, cleaning: pd.DataFrame, hourly: pd.DataFrame, zones: pd.DataFrame
) -> list[checks.CheckResult]:
    kept_rows = int(cleaning.loc[cleaning["reason"] == "kept", "rows"].sum())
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
            checks.unique(hourly, ["date", "hour"]),
            checks.in_range(hourly, "hour", 0, 23),
            checks.custom(
                "hourly_matches_kept",
                int(hourly["trips"].sum()) == kept_rows,
                f"{int(hourly['trips'].sum()):,} hourly trips vs {kept_rows:,} kept rows",
            ),
            checks.unique(zones, ["month", "location_id"]),
            checks.custom(
                "zones_match_kept",
                int(zones["trips"].sum()) == kept_rows,
                f"{int(zones['trips'].sum()):,} zone trips vs {kept_rows:,} kept rows",
            ),
        ]
    )


def run(session: requests.Session | None = None) -> dict:
    session = session or http_session()
    months = target_months(latest_published_month(session))

    outputs = {
        "daily": DAILY_OUTPUT,
        "hourly": HOURLY_OUTPUT,
        "zones": ZONES_OUTPUT,
        "cleaning": CLEANING_OUTPUT,
    }
    tables = {name: read_parquet(path) for name, path in outputs.items()}

    # A month counts as done only if every table already has it, so adding a new
    # table backfills it automatically.
    done = set(months)
    for table in tables.values():
        done &= set(table["month"]) if table is not None else set()
    todo = [m for m in months if m not in done]

    new = {name: [] for name in outputs}
    with tempfile.TemporaryDirectory() as tmp:
        for month in todo:
            path = download(month, Path(tmp) / f"{month}.parquet", session)
            for name, frame in process_file(path, month).items():
                new[name].append(frame)
            path.unlink()

    for name, table in tables.items():
        # Drop reprocessed months before adding them back, and keep the rolling window.
        old = [table[~table["month"].isin(todo)]] if table is not None else []
        combined = pd.concat([*old, *new[name]], ignore_index=True)
        tables[name] = combined[combined["month"].isin(months)]

    daily = tables["daily"].sort_values("date").reset_index(drop=True)
    hourly = tables["hourly"].sort_values(["date", "hour"]).reset_index(drop=True)
    zones = tables["zones"].sort_values(["month", "trips"], ascending=[True, False])
    zones = zones.reset_index(drop=True)
    cleaning = tables["cleaning"].sort_values(["month", "rows"], ascending=[True, False])
    cleaning = cleaning.reset_index(drop=True)

    results = validate(daily, cleaning, hourly, zones)
    write_parquet(daily, DAILY_OUTPUT)
    write_parquet(hourly, HOURLY_OUTPUT)
    write_parquet(zones, ZONES_OUTPUT)
    write_parquet(cleaning, CLEANING_OUTPUT)
    return {
        "rows": len(daily),
        "raw_rows": int(cleaning["rows"].sum()),
        "months_processed_this_run": todo,
        "source": SOURCE,
        "covers": f"{months[0]} to {months[-1]}",
        "checks": [r.to_dict() for r in results],
    }
