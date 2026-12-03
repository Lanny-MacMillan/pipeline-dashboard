# Pipeline Dashboard

Python data pipelines that pull public data every day, clean it, check it, and publish it to a
Streamlit dashboard. There's no backend and no database. A scheduled GitHub Action runs the
pipelines and commits small Parquet files, and the app reads them.

The main dataset is every NYC yellow cab trip for the last two years (93 million raw rows),
joined with daily weather. A regression model on top forecasts daily ridership and measures what
actually moves it: snow does, rain doesn't.

![Chart lab: average trips by weekday and hour as a 3D surface](docs/chart-lab-surface.png)

## What's in it

- **Four pipelines** (weather, taxi, a join of the two, and a forecast), each going
  extract → clean → check → publish.
- **A forecast model** that is backtested on two months it never saw and only publishes if it
  beats a simple baseline.
- **Row-level cleaning** in DuckDB. Every raw taxi row is tagged with the first rule it breaks,
  so the dashboard can show exactly what was thrown out and why.
- **Data quality checks** run before anything is written. If one fails, the last good data
  stays live and the failure shows up on the health page.
- **Incremental loads.** The taxi pipeline only downloads months it hasn't processed yet and
  keeps a rolling 24-month window.
- **A Chart lab page** with interactive Plotly views: a 3D surface, a Sankey of the cleaning
  step, a calendar heatmap, a 24-hour polar clock and a borough/zone treemap.
- **Fully automated.** GitHub Actions run the pipelines daily, run CI on every push, and keep
  the free Streamlit host awake.

## How it fits together

```mermaid
flowchart LR
    A[Open-Meteo API] --> W[weather pipeline]
    B[NYC TLC monthly files] --> T[taxi pipeline]
    W --> J[taxi × weather join]
    T --> J
    J --> F[forecast]
    W --> F
    W --> D[(data/*.parquet<br/>manifest.json)]
    T --> D
    J --> D
    F --> D
    D --> S[Streamlit app]
```

The pipelines write their outputs with an atomic rename, so the app never reads a half-written
file. `data/manifest.json` records each run: status, row counts, how long it took, what it
covers and the result of every check.

## Pipelines

| Pipeline | Source | Output |
| --- | --- | --- |
| `weather` | [Open-Meteo](https://open-meteo.com/) historical API | Daily high/low, rain, snow and wind for NYC, Chicago, Dallas and Seattle since Jan 2024. Full refresh each run. |
| `taxi` | [NYC TLC trip records](https://www.nyc.gov/site/tlc/about/tlc-trip-record-data.page) | Monthly yellow cab files (~4M trips each) cleaned down to daily totals, hourly totals, pickups per zone and a cleaning report. |
| `taxi_weather` | the two above | One row per day with trips, fares and that day's NYC weather. |
| `forecast` | `taxi_weather` and `weather` | Predicted trips per day (backtest and future), and the size of each effect in the model. |

### Cleaning rules (taxi)

Each raw trip gets the first rule it breaks, or `kept`:

1. `missing_timestamp`
2. `outside_month` (the raw files include trips dated years off)
3. `dropoff_before_pickup`
4. `trip_over_6_hours`
5. `zero_distance`
6. `distance_over_100_miles`
7. `non_positive_fare`
8. `fare_over_500`
9. `non_positive_total`

Over the current window that keeps 86.7M of 93.5M rows (92.8%). Fares of $0 or less and
zero-distance trips are the two biggest reasons rows get dropped.

![Where the raw rows go, and a year of daily trips](docs/chart-lab-flow.png)

### Data checks

Every pipeline checks its output before publishing:

- not empty, no nulls in key columns, unique keys
- values inside sane ranges (fares, distances, temperatures, tip %)
- no missing days, and data fresh enough to trust
- pipeline-specific checks: daily low is never above the high, at least 85% of raw taxi rows
  kept each month, hourly and zone totals add up to exactly the kept rows, the join covers
  every day both sources have, and the forecast beats its baseline

37 checks run on each daily refresh. The health page shows each one with its result.

![Pipeline health page](docs/health.png)

## Forecast model

A linear regression on log(trips), so each coefficient reads as a percent change.

- **Starting point:** trips on the same weekday 52 weeks earlier. That carries the seasonal
  pattern, and the model learns how much to trust it (a weight of about 0.6).
- **Adjusted for:** weekday, federal holidays, the week between Christmas and New Year, summer
  break, rain, snow, and how far the daily high is outside 40–80°F.
- **Summer break** runs from July 1 to Labor Day. NYC's summer slowdown ends when school starts,
  and Labor Day moves each year, so a calendar month alone misses it. The first version of the
  model missed the days before Labor Day 2026 by about 30%, and this term is the fix.

**How it's tested.** The pipeline fits on everything except the last 61 days, predicts those
days, and compares against the plain baseline: the same weekday one year earlier, unadjusted.
It only publishes if it wins. Right now the model misses by 5.4% a day on average, against 6.8%
for the baseline, and 93% of the held-out days fall inside its 80% prediction band. Then it
refits on all the data and forecasts the days that already have weather but no published taxi
data yet.

**What it found** (with 95% ranges):

| Effect | Change in trips |
| --- | --- |
| Each inch of snow | −12.5% (−14.2% to −10.8%) |
| Federal holiday | −10.2% (−15.8% to −4.2%) |
| Summer break | −10.1% (−13.0% to −7.2%) |
| Each 10°F below 40°F | +3.3% (+0.7% to +6.0%) |
| Each inch of rain | +1.8% (−1.8% to +5.6%), no clear effect |

Rain looks like it matters when you compare rainy and dry days directly, but once snow, cold,
holidays and the time of year are accounted for, the effect isn't distinguishable from zero.

The tests check the model on synthetic data with known effects (it recovers a −20% snow effect
within 2 points), that the backtest can't see held-out days, and that a forecast that loses to
the baseline is blocked.

![Forecast page: actual vs predicted trips](docs/forecast.png)

![Model effects](docs/forecast-effects.png)

## Dashboard pages

| Page | What it shows |
| --- | --- |
| Taxi vs weather | Rainy vs dry days, weekday vs weekend, and trips against temperature |
| NYC Taxi | Monthly KPIs, the daily trend, busiest weekdays, fares by month and the cleaning report |
| Chart lab | 3D weekday × hour surface, cleaning Sankey, calendar heatmap, polar clock, zone treemap |
| Forecast | Backtest and forecast against actuals, model effects with their ranges, how the model works |
| Weather | Temperature bands and monthly rain for each city |
| Pipeline health | The flow diagram, last run times and every check result |

![The 24-hour clock and pickups by zone](docs/chart-lab-clock.png)

## Tech

- **Python 3.12** with [uv](https://docs.astral.sh/uv/) for dependencies
- **DuckDB** to clean and aggregate the raw Parquet files without loading them into memory
- **pandas** and **pyarrow** for the smaller tables
- **statsmodels** for the forecast regression and its prediction intervals
- **Streamlit** for the app, **Altair** and **Plotly** for charts
- **pytest** and **ruff** for tests and linting
- **GitHub Actions** for scheduling, CI and the keep-awake job (Playwright)

## Project layout

```
app.py                         Streamlit app
src/pipeline_dashboard/
    config.py                  cities, date ranges, window sizes
    checks.py                  data quality checks
    io.py                      HTTP session with retries, atomic file writes
    weather.py                 weather pipeline
    taxi.py                    taxi pipeline (DuckDB cleaning SQL lives here)
    taxi_weather.py            join pipeline
    forecast.py                forecast model, backtest and baseline
    run.py                     runs the pipelines and writes the manifest
    charts.py                  Plotly figures for the Chart lab
    theme.py                   shared dark theme for Streamlit, Altair and Plotly
    reference/                 TLC taxi zone lookup
data/                          published Parquet files and manifest.json
tests/                         unit tests and a smoke test that renders every page
scripts/keep_awake.py          wakes the hosted app if it has gone to sleep
.github/workflows/             daily pipelines, CI, keep-awake
```

## Run it locally

Needs [uv](https://docs.astral.sh/uv/).

```bash
uv sync
uv run run-pipelines                 # all pipelines (first taxi run downloads ~1.6 GB, ~2 min)
uv run run-pipelines --only weather  # just one
uv run streamlit run app.py
uv run pytest
```

The repo already includes published data, so the app runs without running the pipelines first.

To add a city, append it to `CITIES` in `src/pipeline_dashboard/config.py`.

## Automation

- `pipelines.yml` runs daily at 11:00 UTC: tests, then the pipelines, then it commits `data/`.
- `ci.yml` runs lint, the format check and tests on every push and pull request.
- `keep-awake.yml` checks the hosted app every 6 hours. Streamlit Community Cloud puts idle apps
  to sleep, and this clicks the wake button if it has. Set the `APP_URL` repository variable to
  turn it on.

## Data credits

Weather data by [Open-Meteo.com](https://open-meteo.com/), licensed
[CC BY 4.0](https://creativecommons.org/licenses/by/4.0/). Trip data and the taxi zone lookup
from the [NYC Taxi & Limousine Commission](https://www.nyc.gov/site/tlc/about/tlc-trip-record-data.page).
