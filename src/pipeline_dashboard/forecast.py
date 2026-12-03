"""Forecast pipeline: predict daily NYC taxi trips from last year, the calendar and the weather.

The model is a linear regression on log(trips), so coefficients read as percent
changes ("an inch of snow costs X% of trips"). Inputs:

- trips on the same weekday 52 weeks earlier. This carries the seasonal pattern,
  and the model learns how much to trust it.
- weekday
- federal holidays and the week between Christmas and New Year
- summer break, July 1 through Labor Day. NYC's summer slowdown ends when school
  starts, and Labor Day moves each year, so last year's date doesn't line up
- rain, snow, and how far the high temperature is outside a comfortable range

It is tested honestly: fit on everything except the last BACKTEST_DAYS, predict
those days, and compare against the plain baseline (the same weekday one year
earlier, unadjusted). The forecast is only published if it beats that baseline.
Then the model is refit on all the data and predicts the days that already have
weather but whose taxi files are not published yet.
"""

import numpy as np
import pandas as pd
import statsmodels.api as sm
from pandas.tseries.holiday import USFederalHolidayCalendar

from . import checks
from .config import DATA_DIR, TAXI_CITY
from .io import write_parquet
from .taxi_weather import OUTPUT as TAXI_WEATHER
from .weather import OUTPUT as WEATHER

SOURCE = "Regression model fit to the taxi and weather pipelines"
DAILY_OUTPUT = DATA_DIR / "forecast_daily.parquet"
EFFECTS_OUTPUT = DATA_DIR / "forecast_effects.parquet"

LAG = pd.Timedelta(weeks=52)  # same weekday, one year earlier
BACKTEST_DAYS = 61
INTERVAL = 0.8  # width of the prediction band
MAX_BACKTEST_MAPE = 15.0  # percent; above this the forecast is not published

HOT_F, COLD_F = 80, 40  # comfortable range for the daily high
WEEKDAYS = ["Mon", "Tue", "Wed", "Thu", "Fri", "Sat", "Sun"]

# Model terms shown on the dashboard, labelled by the unit each effect is measured in.
EFFECT_LABELS = {
    "rain_in": "Each inch of rain",
    "snow_in": "Each inch of snow",
    "hot_10f": "Each 10°F above 80°F",
    "cold_10f": "Each 10°F below 40°F",
    "holiday": "Federal holiday",
    "holiday_week": "Christmas to New Year",
    "summer_break": "Summer break",
}


def labor_day(year: int) -> pd.Timestamp:
    """First Monday in September."""
    first = pd.Timestamp(year=year, month=9, day=1)
    return first + pd.Timedelta(days=(7 - first.day_of_week) % 7)


def summer_break(date: pd.Series) -> pd.Series:
    ends = date.dt.year.map(labor_day)
    return (date.dt.month >= 7) & (date <= ends)


def features(days: pd.DataFrame, trips_by_date: pd.Series) -> pd.DataFrame:
    """Model inputs for the given days. `trips_by_date` supplies last year's values."""
    date = pd.to_datetime(days["date"])
    holidays = USFederalHolidayCalendar().holidays(date.min() - LAG, date.max())
    X = pd.DataFrame(index=days.index)
    X["const"] = 1.0
    X["last_year"] = np.log((date - LAG).map(trips_by_date))
    for i, d in enumerate(WEEKDAYS[1:], start=1):
        X[f"day_{d}"] = (date.dt.day_of_week == i).astype(float)
    X["holiday"] = date.isin(holidays).astype(float)
    X["holiday_week"] = (
        ((date.dt.month == 12) & (date.dt.day >= 24)) | ((date.dt.month == 1) & (date.dt.day == 1))
    ).astype(float)
    X["summer_break"] = summer_break(date).astype(float)
    X["rain_in"] = days["precip_in"].clip(upper=3).to_numpy()
    X["snow_in"] = days["snow_in"].clip(upper=8).to_numpy()
    X["hot_10f"] = (days["temp_max_f"] - HOT_F).clip(lower=0).to_numpy() / 10
    X["cold_10f"] = (COLD_F - days["temp_max_f"]).clip(lower=0).to_numpy() / 10
    return X


def fit(history: pd.DataFrame, trips_by_date: pd.Series):
    X = features(history, trips_by_date)
    usable = X["last_year"].notna()
    return sm.OLS(np.log(history.loc[usable, "trips"].to_numpy()), X[usable]).fit()


def predict(model, days: pd.DataFrame, trips_by_date: pd.Series) -> pd.DataFrame:
    X = features(days, trips_by_date)
    X = X[X["last_year"].notna()]
    frame = model.get_prediction(X).summary_frame(alpha=1 - INTERVAL)
    return pd.DataFrame(
        {
            "predicted": np.exp(frame["mean"]).round(0).to_numpy(),
            "lower": np.exp(frame["obs_ci_lower"]).round(0).to_numpy(),
            "upper": np.exp(frame["obs_ci_upper"]).round(0).to_numpy(),
        },
        index=X.index,
    )


def mape(actual: pd.Series, predicted: pd.Series) -> float:
    return float((abs(actual - predicted) / actual).mean() * 100)


def effects(model) -> pd.DataFrame:
    ci = model.conf_int(alpha=0.05)
    rows = [
        {
            "term": term,
            "label": label,
            "effect_pct": round((np.exp(model.params[term]) - 1) * 100, 1),
            "low_pct": round((np.exp(ci.loc[term, 0]) - 1) * 100, 1),
            "high_pct": round((np.exp(ci.loc[term, 1]) - 1) * 100, 1),
        }
        for term, label in EFFECT_LABELS.items()
    ]
    return pd.DataFrame(rows)


def build(taxi_weather: pd.DataFrame, weather: pd.DataFrame) -> dict:
    history = taxi_weather.sort_values("date").reset_index(drop=True)
    trips_by_date = history.set_index("date")["trips"]
    nyc = weather[weather["city"] == TAXI_CITY]

    # 1. Backtest: hold out the last BACKTEST_DAYS. Last year's values for those
    #    days come from well before the cutoff, so nothing leaks from the future.
    train, test = history.iloc[:-BACKTEST_DAYS], history.iloc[-BACKTEST_DAYS:]
    test = test.join(predict(fit(train, trips_by_date), test, trips_by_date))
    test["baseline"] = (test["date"] - LAG).map(trips_by_date)

    # 2. Refit on everything and predict days that have weather but no taxi data yet.
    model = fit(history, trips_by_date)
    fitted = history.iloc[:-BACKTEST_DAYS]
    fitted = fitted.join(predict(model, fitted, trips_by_date), how="inner")
    future = nyc[nyc["date"] > history["date"].max()].sort_values("date").reset_index(drop=True)
    future = future.join(predict(model, future, trips_by_date), how="inner")

    cols = ["date", "actual", "predicted", "lower", "upper", "segment"]
    daily = pd.concat(
        [
            fitted.rename(columns={"trips": "actual"}).assign(segment="fit")[cols],
            test.rename(columns={"trips": "actual"}).assign(segment="backtest")[cols],
            future.assign(actual=np.nan, segment="future")[cols],
        ],
        ignore_index=True,
    )
    return {"daily": daily, "effects": effects(model), "test": test, "model": model}


def scores(test: pd.DataFrame) -> tuple[float, float]:
    base = test.dropna(subset=["baseline"])
    return mape(test["trips"], test["predicted"]), mape(base["trips"], base["baseline"])


def validate(result: dict) -> list[checks.CheckResult]:
    daily, test = result["daily"], result["test"]
    model_mape, baseline_mape = scores(test)
    future = daily[daily["segment"] == "future"]
    inside = test["trips"].between(test["lower"], test["upper"]).mean()
    return checks.enforce(
        [
            checks.not_empty(daily),
            checks.unique(daily, ["date"]),
            checks.no_nulls(daily, ["date", "predicted", "lower", "upper"]),
            checks.no_date_gaps(daily, "date"),
            checks.custom(
                "backtest_accuracy",
                model_mape <= MAX_BACKTEST_MAPE,
                f"{model_mape:.1f}% average error on the last {BACKTEST_DAYS} days "
                f"(limit {MAX_BACKTEST_MAPE:.0f}%)",
            ),
            checks.custom(
                "beats_baseline",
                model_mape < baseline_mape,
                f"model {model_mape:.1f}% vs same-weekday-last-year {baseline_mape:.1f}%",
            ),
            checks.custom(
                "band_coverage",
                inside >= 0.6,
                f"{inside:.0%} of held-out days inside the {INTERVAL:.0%} band",
            ),
            checks.custom(
                "has_future_days",
                len(future) > 0,
                f"{len(future)} days forecast past the last taxi data",
            ),
        ]
    )


def run() -> dict:
    if not TAXI_WEATHER.exists() or not WEATHER.exists():
        raise RuntimeError("The taxi_weather and weather outputs must exist first")
    result = build(pd.read_parquet(TAXI_WEATHER), pd.read_parquet(WEATHER))
    results = validate(result)
    write_parquet(result["daily"], DAILY_OUTPUT)
    write_parquet(result["effects"], EFFECTS_OUTPUT)

    model, daily = result["model"], result["daily"]
    model_mape, baseline_mape = scores(result["test"])
    future = daily[daily["segment"] == "future"]
    return {
        "rows": len(daily),
        "source": SOURCE,
        "covers": f"{future['date'].min():%Y-%m-%d} to {future['date'].max():%Y-%m-%d}",
        "metrics": {
            "backtest_days": BACKTEST_DAYS,
            "backtest_mape": round(model_mape, 2),
            "baseline_mape": round(baseline_mape, 2),
            "last_year_weight": round(float(model.params["last_year"]), 3),
            "r_squared": round(float(model.rsquared), 3),
            "train_days": int(model.nobs),
        },
        "checks": [r.to_dict() for r in results],
    }
