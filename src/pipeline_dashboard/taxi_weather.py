"""Join pipeline: NYC taxi daily totals + NYC weather -> one table for analysis.

Runs after the other two and reads only their published, already-checked outputs.
"""

import pandas as pd

from . import checks
from .config import DATA_DIR, RAINY_DAY_INCHES, TAXI_CITY
from .io import write_parquet
from .taxi import DAILY_OUTPUT as TAXI_DAILY
from .weather import OUTPUT as WEATHER_DAILY

SOURCE = "Joined from the taxi and weather pipelines"
OUTPUT = DATA_DIR / "taxi_weather_daily.parquet"


def transform(taxi: pd.DataFrame, weather: pd.DataFrame) -> pd.DataFrame:
    city = weather[weather["city"] == TAXI_CITY].drop(columns=["city", "city_name"])
    df = taxi.drop(columns=["month"]).merge(city, on="date", how="inner", validate="one_to_one")
    df["weekday"] = df["date"].dt.day_name()
    df["is_weekend"] = df["date"].dt.dayofweek >= 5
    df["rainy"] = df["precip_in"] >= RAINY_DAY_INCHES
    df["snowy"] = df["snow_in"] > 0
    return df.sort_values("date").reset_index(drop=True)


def validate(df: pd.DataFrame, taxi: pd.DataFrame, weather: pd.DataFrame) -> list:
    city_days = weather[weather["city"] == TAXI_CITY]["date"]
    expected = int(taxi["date"].isin(city_days).sum())
    return checks.enforce(
        [
            checks.not_empty(df),
            checks.unique(df, ["date"]),
            checks.custom(
                "join_complete",
                len(df) == expected,
                f"{len(df):,} joined days of {expected:,} days both sources cover",
            ),
            checks.no_nulls(df, ["trips", "temp_max_f", "precip_in"]),
        ]
    )


def run() -> dict:
    if not TAXI_DAILY.exists() or not WEATHER_DAILY.exists():
        raise RuntimeError("Taxi and weather outputs must exist before the join runs")
    taxi = pd.read_parquet(TAXI_DAILY)
    weather = pd.read_parquet(WEATHER_DAILY)
    df = transform(taxi, weather)
    results = validate(df, taxi, weather)
    write_parquet(df, OUTPUT)
    return {
        "rows": len(df),
        "source": SOURCE,
        "covers": f"{df['date'].min():%Y-%m-%d} to {df['date'].max():%Y-%m-%d}",
        "checks": [r.to_dict() for r in results],
    }
