from datetime import date

import pytest

from pipeline_dashboard import weather
from pipeline_dashboard.checks import DataQualityError
from pipeline_dashboard.config import CITIES

NYC = CITIES[0]


def payload(days=3, trailing_empty=0):
    n = days + trailing_empty
    pad = [None] * trailing_empty
    return {
        "daily": {
            "time": [f"2026-01-{d:02d}" for d in range(1, n + 1)],
            "temperature_2m_max": [40.0] * days + pad,
            "temperature_2m_min": [30.0] * days + pad,
            "precipitation_sum": [0.2] * days + pad,
            "snowfall_sum": [0.0] * days + pad,
            "wind_speed_10m_max": [10.0] * days + pad,
        }
    }


def test_transform_renames_and_tags_city():
    df = weather.transform(payload(), NYC)
    assert list(df.columns[:3]) == ["city", "city_name", "date"]
    assert df["temp_max_f"].tolist() == [40.0, 40.0, 40.0]
    assert (df["city"] == "nyc").all()


def test_transform_trims_trailing_incomplete_days():
    df = weather.transform(payload(days=3, trailing_empty=2), NYC)
    assert len(df) == 3


def test_validate_passes_clean_data():
    df = weather.transform(payload(), NYC)
    weather.validate(df, today=date(2026, 1, 5))


def test_validate_rejects_low_above_high():
    df = weather.transform(payload(), NYC)
    df.loc[0, "temp_min_f"] = 99
    with pytest.raises(DataQualityError, match="min_below_max"):
        weather.validate(df, today=date(2026, 1, 5))


def test_validate_rejects_stale_data():
    df = weather.transform(payload(), NYC)
    with pytest.raises(DataQualityError, match="fresh"):
        weather.validate(df, today=date(2026, 3, 1))
