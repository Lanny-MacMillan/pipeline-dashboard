# Pipeline Dashboard

Python data pipelines that pull public data every day, clean it, check it, and publish it to a
Streamlit dashboard. There's no backend: a scheduled GitHub Action runs the pipelines and commits
small, clean Parquet files, and the app reads them.

```
Open-Meteo API ──> weather pipeline ──┐
                                      ├──> taxi × weather join ──> data/*.parquet ──> Streamlit app
NYC TLC files ───> taxi pipeline ─────┘
```

## Pipelines

| Pipeline | Source | What it does |
| --- | --- | --- |
| `weather` | [Open-Meteo](https://open-meteo.com/) historical API | Daily high/low, precipitation, snow and wind for each city in `config.py`. Full refresh. |
| `taxi` | [NYC TLC trip records](https://www.nyc.gov/site/tlc/about/tlc-trip-record-data.page) | Downloads monthly yellow-cab files (~4M trips each), cleans them with DuckDB, keeps daily, hourly and per-pickup-zone aggregates. Incremental: only new months are downloaded. Rolling 12-month window. |
| `taxi_weather` | the two above | Joins taxi days to NYC weather to compare ridership on rainy and dry days. |

### Cleaning (taxi)

Every raw trip gets the first rule it breaks, or `kept`. The dashboard shows the counts per month.

`missing_timestamp` · `outside_month` (e.g. trips dated 2009) · `dropoff_before_pickup` ·
`trip_over_6_hours` · `zero_distance` · `distance_over_100_miles` · `non_positive_fare` ·
`fare_over_500` · `non_positive_total`

### Data checks

Each pipeline runs checks before publishing: not empty, no nulls, unique keys, values in range,
no missing days, fresh enough, plus pipeline-specific ones (daily low ≤ high, ≥ 85% of raw taxi
rows kept, hourly and zone totals add up to exactly the kept rows, the join covers every overlapping
day). If any check fails, nothing is written, the
last good data stays live, and `data/manifest.json` records the failure for the health page.

## Dashboard

Pages for each pipeline, a health page that reads the manifest, and a **Chart lab** with
interactive Plotly views of the taxi data: a 3D weekday × hour surface, a Sankey of where the raw
rows go during cleaning, a calendar heatmap, a 24-hour polar clock and a borough/zone treemap.
Dark theme throughout (`.streamlit/config.toml` and `src/pipeline_dashboard/theme.py`).

## Run it locally

Needs [uv](https://docs.astral.sh/uv/).

```bash
uv sync
uv run run-pipelines                 # all pipelines (first taxi run downloads ~800 MB, ~1 min)
uv run run-pipelines --only weather  # just one
uv run streamlit run app.py
uv run pytest
```

Add a city: append it to `CITIES` in `src/pipeline_dashboard/config.py`.

## Automation

- `pipelines.yml`: daily at 11:00 UTC. Runs tests, then the pipelines, then commits `data/`.
- `ci.yml`: lint, format check and tests on every push and pull request.
- `keep-awake.yml`: Streamlit Community Cloud sleeps idle apps; this wakes it every 6 hours.
  Set the `APP_URL` repository variable to turn it on.

## Data credits

Weather data by [Open-Meteo.com](https://open-meteo.com/), licensed
[CC BY 4.0](https://creativecommons.org/licenses/by/4.0/). Trip data from the NYC Taxi & Limousine
Commission. Taxi zone names from the TLC taxi zone lookup table
(`src/pipeline_dashboard/reference/`).
