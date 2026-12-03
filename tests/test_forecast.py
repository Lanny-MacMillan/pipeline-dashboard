import numpy as np
import pandas as pd
import pytest

from pipeline_dashboard import forecast
from pipeline_dashboard.checks import DataQualityError


def synthetic(days=730, seed=0):
    """Two years of trips with known effects: -20% per inch of snow, -10% on holidays."""
    rng = np.random.default_rng(seed)
    date = pd.date_range("2024-10-01", periods=days)
    season = 1 + 0.1 * np.sin(2 * np.pi * date.day_of_year / 365.25)
    weekday = np.array([1.0, 1.1, 1.15, 1.2, 1.2, 1.25, 1.05])[date.day_of_week]
    snow = np.where(rng.random(days) < 0.05, rng.uniform(1, 4, days), 0.0)
    holidays = forecast.USFederalHolidayCalendar().holidays(date.min(), date.max())
    holiday = date.isin(holidays)
    trips = 100_000 * season * weekday * np.exp(np.log(0.8) * snow) * np.where(holiday, 0.9, 1.0)
    trips *= np.exp(rng.normal(0, 0.02, days))
    return pd.DataFrame(
        {
            "date": date,
            "trips": trips.round(),
            # Rain and temperature vary but have no real effect on trips.
            "precip_in": np.where(rng.random(days) < 0.3, rng.uniform(0, 1.5, days), 0.0),
            "snow_in": snow,
            "temp_max_f": rng.uniform(25, 95, days),
        }
    )


def weather_for(history, extra_days=30):
    dates = pd.date_range(
        history["date"].min(), history["date"].max() + pd.Timedelta(days=extra_days)
    )
    return pd.DataFrame(
        {"city": "nyc", "date": dates, "precip_in": 0.0, "snow_in": 0.0, "temp_max_f": 60.0}
    )


def test_labor_day_and_summer_break():
    assert forecast.labor_day(2025) == pd.Timestamp("2025-09-01")
    assert forecast.labor_day(2026) == pd.Timestamp("2026-09-07")
    dates = pd.Series(pd.to_datetime(["2026-06-30", "2026-07-01", "2026-09-07", "2026-09-08"]))
    assert forecast.summer_break(dates).tolist() == [False, True, True, False]


def test_model_recovers_known_effects():
    history = synthetic()
    result = forecast.build(history, weather_for(history))
    effects = result["effects"].set_index("term")["effect_pct"]
    assert effects["snow_in"] == pytest.approx(-20, abs=2)
    assert effects["holiday"] == pytest.approx(-10, abs=4)


def test_forecast_is_blocked_when_it_loses_to_the_baseline():
    history = synthetic()
    result = forecast.build(history, weather_for(history))
    # Make the model's held-out predictions clearly worse than last year's values.
    result["test"]["predicted"] = result["test"]["baseline"] * 1.3
    with pytest.raises(DataQualityError) as err:
        forecast.validate(result)
    failed = {r.name for r in err.value.results if not r.passed}
    assert "beats_baseline" in failed


def test_future_days_are_forecast_without_actuals():
    history = synthetic()
    daily = forecast.build(history, weather_for(history, extra_days=30))["daily"]
    future = daily[daily["segment"] == "future"]
    assert len(future) == 30
    assert future["actual"].isna().all()
    assert (future["lower"] <= future["predicted"]).all()
    assert (future["predicted"] <= future["upper"]).all()


def test_backtest_only_uses_data_before_the_cutoff():
    history = synthetic()
    # Wreck the held-out days. If they leaked into training, the snow estimate would move.
    broken = history.copy()
    broken.loc[broken.index[-forecast.BACKTEST_DAYS :], "trips"] *= 3
    clean = forecast.build(history, weather_for(history))["test"]["predicted"]
    leaked = forecast.build(broken, weather_for(broken))["test"]["predicted"]
    pd.testing.assert_series_equal(clean, leaked)
