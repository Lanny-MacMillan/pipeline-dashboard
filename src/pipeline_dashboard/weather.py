"""Weather pipeline: Open-Meteo historical API -> clean daily table per city.

Small enough to fully refresh on every run.
"""

from datetime import date, timedelta

import pandas as pd
import requests

from . import checks
from .config import CITIES, DATA_DIR, WEATHER_START, City
from .io import http_session, write_parquet

ARCHIVE_URL = "https://archive-api.open-meteo.com/v1/archive"
SOURCE = "Open-Meteo historical weather API (open-meteo.com, CC BY 4.0)"
OUTPUT = DATA_DIR / "weather_daily.parquet"

# Open-Meteo field -> our column name
FIELDS = {
    "temperature_2m_max": "temp_max_f",
    "temperature_2m_min": "temp_min_f",
    "precipitation_sum": "precip_in",
    "snowfall_sum": "snow_in",
    "wind_speed_10m_max": "wind_max_mph",
}

# The archive lags real time by several days; ask only for settled days.
ARCHIVE_LAG_DAYS = 7


def extract(city: City, start: str, end: str, session: requests.Session) -> dict:
    params = {
        "latitude": city.latitude,
        "longitude": city.longitude,
        "start_date": start,
        "end_date": end,
        "daily": ",".join(FIELDS),
        "timezone": city.timezone,
        "temperature_unit": "fahrenheit",
        "precipitation_unit": "inch",
        "wind_speed_unit": "mph",
    }
    response = session.get(ARCHIVE_URL, params=params, timeout=60)
    response.raise_for_status()
    return response.json()


def transform(payload: dict, city: City) -> pd.DataFrame:
    daily = payload["daily"]
    df = pd.DataFrame({"date": pd.to_datetime(daily["time"])})
    for field, column in FIELDS.items():
        df[column] = pd.to_numeric(pd.Series(daily[field]), errors="coerce").round(2)

    # Trailing days can come back empty while the archive catches up. Trim them
    # so the table ends on the last complete day instead of carrying nulls.
    values = df[list(FIELDS.values())]
    complete = values.notna().all(axis=1)
    if complete.any():
        df = df.loc[: complete[complete].index.max()]

    df.insert(0, "city", city.key)
    df.insert(1, "city_name", city.name)
    return df.reset_index(drop=True)


def validate(df: pd.DataFrame, today: date | None = None) -> list[checks.CheckResult]:
    return checks.enforce(
        [
            checks.not_empty(df),
            checks.no_nulls(df, ["city", "date", *FIELDS.values()]),
            checks.unique(df, ["city", "date"]),
            checks.in_range(df, "temp_max_f", -60, 130),
            checks.in_range(df, "temp_min_f", -60, 130),
            checks.in_range(df, "precip_in", 0, 20),
            checks.in_range(df, "snow_in", 0, 60),
            checks.in_range(df, "wind_max_mph", 0, 200),
            checks.custom(
                "min_below_max",
                (df["temp_min_f"] <= df["temp_max_f"]).all(),
                "daily low never above daily high",
            ),
            checks.no_date_gaps(df, "date", group="city"),
            checks.fresh(df, "date", max_age_days=14, today=today),
        ]
    )


def run(session: requests.Session | None = None) -> dict:
    session = session or http_session()
    end = (date.today() - timedelta(days=ARCHIVE_LAG_DAYS)).isoformat()
    frames = [transform(extract(city, WEATHER_START, end, session), city) for city in CITIES]
    df = pd.concat(frames, ignore_index=True)
    results = validate(df)
    write_parquet(df, OUTPUT)
    return {
        "rows": len(df),
        "source": SOURCE,
        "covers": f"{df['date'].min():%Y-%m-%d} to {df['date'].max():%Y-%m-%d}",
        "checks": [r.to_dict() for r in results],
    }
