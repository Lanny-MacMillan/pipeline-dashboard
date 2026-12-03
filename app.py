"""Streamlit dashboard. Reads only the clean files the pipelines publish to data/."""

import json
from datetime import datetime
from pathlib import Path

import altair as alt
import pandas as pd
import streamlit as st

from pipeline_dashboard import charts, theme

DATA = Path(__file__).parent / "data"
RAINY_IN = 0.1

st.set_page_config(page_title="Pipeline Dashboard", page_icon="📊", layout="wide")
theme.register()
st.markdown(theme.CSS, unsafe_allow_html=True)
C = theme.COLORS


@st.cache_data(ttl=600)
def load(name: str) -> pd.DataFrame:
    return pd.read_parquet(DATA / f"{name}.parquet")


@st.cache_data(ttl=600)
def manifest() -> dict:
    path = DATA / "manifest.json"
    return json.loads(path.read_text()) if path.exists() else {"pipelines": {}}


def ago(iso: str | None) -> str:
    if not iso:
        return "never"
    then = datetime.fromisoformat(iso)
    hours = (datetime.now(then.tzinfo) - then).total_seconds() / 3600
    if hours < 1:
        return f"{max(1, round(hours * 60))} min ago"
    return f"{hours:.0f}h ago" if hours < 48 else f"{hours / 24:.0f} days ago"


def health_line(name: str) -> None:
    info = manifest()["pipelines"].get(name, {})
    checks = info.get("checks", [])
    passed = sum(c["passed"] for c in checks)
    icon = "✅" if info.get("status") == "success" else "❌"
    st.caption(
        f"{icon} Pipeline `{name}` · last run {ago(info.get('last_run'))} · "
        f"{passed}/{len(checks)} data checks passed · covers {info.get('covers', 'n/a')} · "
        f"source: {info.get('source', 'n/a')}"
    )


def line(df, x, y, title, color=None, y_title=None):
    enc = {
        "x": alt.X(f"{x}:T", title=None),
        "y": alt.Y(f"{y}:Q", title=y_title or y),
        "tooltip": [alt.Tooltip(f"{x}:T"), alt.Tooltip(f"{y}:Q", format=",.2f")],
    }
    if color:
        enc["color"] = alt.Color(f"{color}:N", title=None)
    return alt.Chart(df, title=title).mark_line().encode(**enc)


# ---------------------------------------------------------------- pages


def page_weather() -> None:
    st.header("Weather")
    st.write("Daily weather history per city from the Open-Meteo archive, refreshed daily.")
    df = load("weather_daily")

    cities = sorted(df["city_name"].unique())
    col1, col2 = st.columns([2, 3])
    chosen = col1.multiselect("Cities", cities, default=["New York"])
    period = col2.radio("Period", ["90 days", "1 year", "All"], index=1, horizontal=True)
    if not chosen:
        st.info("Pick at least one city.")
        return

    days = {"90 days": 90, "1 year": 365, "All": None}[period]
    view = df[df["city_name"].isin(chosen)]
    if days:
        view = view[view["date"] > view["date"].max() - pd.Timedelta(days=days)]

    for city in chosen:
        c = view[view["city_name"] == city]
        c1, c2, c3, c4 = st.columns(4)
        c1.metric(f"{city} · avg high", f"{c['temp_max_f'].mean():.0f}°F")
        c2.metric("Avg low", f"{c['temp_min_f'].mean():.0f}°F")
        c3.metric("Rainy days", f"{(c['precip_in'] >= RAINY_IN).sum()}")
        c4.metric("Total precipitation", f"{c['precip_in'].sum():.1f} in")

    if len(chosen) == 1:
        band = (
            alt.Chart(view, title="Daily high and low (°F)")
            .mark_area(opacity=0.35)
            .encode(
                x=alt.X("date:T", title=None),
                y=alt.Y("temp_min_f:Q", title="°F"),
                y2="temp_max_f:Q",
                tooltip=["date:T", "temp_min_f:Q", "temp_max_f:Q"],
            )
        )
        st.altair_chart(band, width="stretch")
    else:
        st.altair_chart(
            line(view, "date", "temp_max_f", "Daily high (°F)", "city_name", "°F"), width="stretch"
        )

    monthly = (
        view.assign(month=view["date"].dt.to_period("M").dt.to_timestamp())
        .groupby(["city_name", "month"], as_index=False)["precip_in"]
        .sum()
    )
    bars = (
        alt.Chart(monthly, title="Monthly precipitation (in)")
        .mark_bar()
        .encode(
            x=alt.X("month:T", title=None),
            y=alt.Y("precip_in:Q", title="inches"),
            color=alt.Color("city_name:N", title=None),
            xOffset="city_name:N",
            tooltip=["city_name:N", alt.Tooltip("month:T", format="%b %Y"), "precip_in:Q"],
        )
    )
    st.altair_chart(bars, width="stretch")
    health_line("weather")


def page_taxi() -> None:
    st.header("NYC Taxi")
    st.write(
        "Every yellow cab trip in NYC, millions per month, cleaned and rolled up to daily totals. "
        "The raw files are messy, so each row is checked against cleaning rules first."
    )
    daily = load("taxi_daily")
    cleaning = load("taxi_cleaning")

    latest_month = daily["month"].max()
    m = daily[daily["month"] == latest_month]
    raw = cleaning.groupby("month")["rows"].sum()
    kept = cleaning[cleaning["reason"] == "kept"].groupby("month")["rows"].sum()

    c1, c2, c3, c4 = st.columns(4)
    c1.metric(f"Trips in {latest_month}", f"{m['trips'].sum() / 1e6:.2f}M")
    c2.metric("Avg fare", f"${(m['avg_fare'] * m['trips']).sum() / m['trips'].sum():.2f}")
    c3.metric("Avg card tip", f"{m['avg_tip_pct'].mean():.1f}%")
    c4.metric("Raw rows kept", f"{kept[latest_month] / raw[latest_month]:.1%}")

    trend = daily[["date", "trips"]].copy()
    trend["7-day average"] = trend["trips"].rolling(7, min_periods=1).mean().round()
    trend = trend.rename(columns={"trips": "Daily trips"}).melt("date", var_name="series")
    st.altair_chart(
        alt.Chart(trend, title="Trips per day")
        .mark_line()
        .encode(
            x=alt.X("date:T", title=None),
            y=alt.Y("value:Q", title="trips"),
            color=alt.Color(
                "series:N",
                title=None,
                scale=alt.Scale(
                    domain=["Daily trips", "7-day average"], range=[C["faint"], C["accent"]]
                ),
                legend=alt.Legend(orient="top", direction="horizontal"),
            ),
            opacity=alt.condition("datum.series == 'Daily trips'", alt.value(0.6), alt.value(1)),
            tooltip=["date:T", "series:N", alt.Tooltip("value:Q", format=",")],
        ),
        width="stretch",
    )

    left, right = st.columns(2)
    order = ["Mon", "Tue", "Wed", "Thu", "Fri", "Sat", "Sun"]
    by_day = (
        daily.assign(weekday=daily["date"].dt.day_name().str[:3])
        .groupby("weekday", as_index=False)["trips"]
        .mean()
    )
    left.altair_chart(
        alt.Chart(by_day, title="Average trips by weekday")
        .mark_bar()
        .encode(
            x=alt.X("weekday:N", sort=order, title=None, axis=alt.Axis(labelAngle=0)),
            y=alt.Y("trips:Q", title="trips"),
            tooltip=["weekday:N", alt.Tooltip("trips:Q", format=",.0f")],
        ),
        width="stretch",
    )
    monthly = daily.groupby("month", as_index=False).agg(
        fare=("avg_fare", "mean"), tip=("avg_tip_pct", "mean")
    )
    monthly["month"] = pd.to_datetime(monthly["month"])
    right.altair_chart(
        alt.Chart(monthly, title="Average fare by month ($)")
        .mark_line(point=True)
        .encode(
            x=alt.X("month:T", title=None, axis=alt.Axis(format="%b %y", labelAngle=0)),
            y=alt.Y("fare:Q", title="$", scale=alt.Scale(zero=False)),
            tooltip=[
                alt.Tooltip("month:T", format="%B %Y"),
                alt.Tooltip("fare:Q", format="$.2f", title="avg fare"),
                alt.Tooltip("tip:Q", format=".1f", title="avg card tip %"),
            ],
        ),
        width="stretch",
    )

    st.subheader("Data cleaning")
    month = st.selectbox("Month", sorted(cleaning["month"].unique(), reverse=True))
    rows = cleaning[cleaning["month"] == month].copy()
    total = rows["rows"].sum()
    rows["share"] = rows["rows"] / total
    dropped = rows[rows["reason"] != "kept"]
    st.write(
        f"**{total:,}** raw rows → **{total - dropped['rows'].sum():,}** kept, "
        f"**{dropped['rows'].sum():,}** removed. Each removed row is tagged with the first rule "
        "it broke:"
    )
    st.altair_chart(
        alt.Chart(dropped, title=f"Rows removed in {month}, by reason")
        .mark_bar()
        .encode(
            y=alt.Y("reason:N", sort="-x", title=None),
            x=alt.X("rows:Q", title="rows"),
            tooltip=[
                "reason:N",
                alt.Tooltip("rows:Q", format=","),
                alt.Tooltip("share:Q", format=".2%"),
            ],
        ),
        width="stretch",
    )
    health_line("taxi")


def page_join() -> None:
    st.header("Do New Yorkers take more cabs when it rains?")
    st.write(
        f'Taxi trips joined to NYC weather by date. A day counts as rainy at {RAINY_IN}" '
        "of precipitation or more. Weekdays and weekends are compared separately because "
        "the day of the week moves ridership more than the weather does."
    )
    df = load("taxi_weather_daily")
    df = df.assign(
        day_type=df["is_weekend"].map({True: "Weekend", False: "Weekday"}),
        weather=df["rainy"].map({True: "Rainy", False: "Dry"}),
    )
    avg = df.groupby(["day_type", "weather"], as_index=False).agg(
        trips=("trips", "mean"), days=("trips", "size")
    )

    cols = st.columns(2)
    for col, kind in zip(cols, ["Weekday", "Weekend"]):
        part = avg[avg["day_type"] == kind].set_index("weather")
        change = part.loc["Rainy", "trips"] / part.loc["Dry", "trips"] - 1
        col.metric(
            f"{kind} trips on rainy days",
            f"{part.loc['Rainy', 'trips']:,.0f}",
            f"{change:+.1%} vs dry",
            help=f"{part.loc['Rainy', 'days']} rainy vs {part.loc['Dry', 'days']} dry days",
        )

    left, right = st.columns(2)
    left.altair_chart(
        alt.Chart(avg, title="Average daily trips")
        .mark_bar()
        .encode(
            x=alt.X("day_type:N", title=None, axis=alt.Axis(labelAngle=0)),
            xOffset="weather:N",
            y=alt.Y("trips:Q", title="trips"),
            color=alt.Color("weather:N", title=None),
            tooltip=["day_type:N", "weather:N", alt.Tooltip("trips:Q", format=",.0f"), "days:Q"],
        ),
        width="stretch",
    )
    right.altair_chart(
        alt.Chart(df, title="Trips vs daily high temperature")
        .mark_circle(opacity=0.6)
        .encode(
            x=alt.X("temp_max_f:Q", title="daily high (°F)", scale=alt.Scale(zero=False)),
            y=alt.Y("trips:Q", title="trips", scale=alt.Scale(zero=False)),
            color=alt.Color("weather:N", title=None),
            shape=alt.Shape("day_type:N", title=None),
            tooltip=["date:T", "trips:Q", "temp_max_f:Q", "precip_in:Q"],
        ),
        width="stretch",
    )
    st.caption(
        "This is a simple comparison, not a causal model: holidays, seasons and events also "
        "move ridership."
    )
    health_line("taxi_weather")


def page_health() -> None:
    st.header("Pipeline health")
    st.write(
        "Each pipeline runs daily in a GitHub Action: **extract → clean → data checks → publish**. "
        "If any check fails, nothing is published and the last good data stays live."
    )
    st.graphviz_chart(
        f"""
        digraph {{
            rankdir=LR; bgcolor="transparent";
            node [shape=box, style="rounded,filled", fillcolor="{C["subtle"]}", color="{C["border"]}",
                  fontcolor="{C["text"]}", fontname="Helvetica", fontsize=11];
            edge [color="{C["faint"]}"];
            meteo [label="Open-Meteo API", fillcolor="{C["surface"]}", fontcolor="{C["muted"]}"];
            tlc   [label="NYC TLC monthly files", fillcolor="{C["surface"]}", fontcolor="{C["muted"]}"];
            w     [label="weather pipeline"];
            t     [label="taxi pipeline"];
            j     [label="taxi × weather join"];
            out   [label="data/*.parquet\\n+ manifest.json", shape=cylinder];
            app   [label="this dashboard", color="{C["accent"]}"];
            meteo -> w; tlc -> t; w -> j; t -> j; w -> out; t -> out; j -> out; out -> app;
        }}
        """
    )
    info = manifest()
    st.caption(f"Manifest written {ago(info.get('generated_at'))}")
    for name, p in info["pipelines"].items():
        checks = p.get("checks", [])
        passed = sum(c["passed"] for c in checks)
        ok = p.get("status") == "success"
        with st.expander(
            f"{'✅' if ok else '❌'} {name} · {passed}/{len(checks)} checks · "
            f"{p.get('rows', 0):,} rows · ran {ago(p.get('last_run'))}",
            expanded=not ok,
        ):
            if not ok:
                st.error(p.get("error", "failed"))
            st.write(
                f"**Source:** {p.get('source')}  \n**Covers:** {p.get('covers')}  \n"
                f"**Duration:** {p.get('duration_s')}s"
            )
            if "raw_rows" in p:
                st.write(f"**Raw rows scanned:** {p['raw_rows']:,}")
            st.dataframe(
                pd.DataFrame(checks).assign(
                    passed=lambda d: d["passed"].map({True: "✅", False: "❌"})
                ),
                hide_index=True,
                width="stretch",
            )


PLOTLY_CONFIG = {"displayModeBar": False}


def plot(fig) -> None:
    st.plotly_chart(fig, width="stretch", config=PLOTLY_CONFIG)


def page_lab() -> None:
    st.header("Chart lab")
    st.caption("The same cleaned taxi data, drawn six ways. Drag the 3D charts to rotate them.")

    hourly = load("taxi_hourly")
    matrix = charts.weekday_hour(hourly)
    peak_day, peak_hour = matrix.stack().idxmax()

    with st.container(border=True):
        head, toggle = st.columns([3, 1], vertical_alignment="center")
        head.subheader("When the city rides")
        head.caption(
            f"Average trips by weekday and hour. Busiest: {peak_day} "
            f"{charts.hour_label(peak_hour)}, {matrix.loc[peak_day, peak_hour]:,.0f} trips."
        )
        view = toggle.segmented_control(
            "View", ["3D", "Heatmap"], default="3D", key="lab_view", label_visibility="collapsed"
        )
        plot(charts.surface(matrix, three_d=view != "Heatmap"))

    left, right = st.columns(2)
    with left.container(border=True):
        flow = charts.cleaning_flow(load("taxi_cleaning"))
        st.subheader("Where the raw rows go")
        st.caption(
            f"{flow['raw']:,} rows in, {flow['kept'] / flow['raw']:.1%} kept. "
            "Each removed row is tagged with the first rule it breaks."
        )
        plot(charts.sankey(flow))
    with right.container(border=True):
        st.subheader("A year of days")
        metric = st.segmented_control(
            "Metric",
            list(charts.CALENDAR_METRICS),
            default="Trips",
            key="lab_calendar",
            label_visibility="collapsed",
        )
        daily = load("taxi_daily")
        low = daily.loc[daily["trips"].idxmin()]
        st.caption(f"Quietest day: {low['date']:%b %-d, %Y} with {low['trips']:,} trips.")
        plot(charts.calendar(daily, metric or "Trips"))

    left, right = st.columns(2)
    with left.container(border=True):
        profile = charts.hour_profile(hourly)
        busy = profile.loc[profile["trips"].idxmax()]
        pricey = profile.loc[profile["avg_fare"].idxmax()]
        st.subheader("The 24-hour clock")
        st.caption(
            f"Trips per hour, colored by fare. Peak at {charts.hour_label(int(busy['hour']))}; "
            f"fares top out at {charts.hour_label(int(pricey['hour']))} "
            f"(${pricey['avg_fare']:.2f})."
        )
        plot(charts.polar_clock(profile))
    with right.container(border=True):
        tree = charts.zone_tree(load("taxi_zones"))
        boroughs = tree[tree["kind"] == "borough"]
        manhattan = boroughs.loc[boroughs["label"] == "Manhattan", "trips"].sum()
        st.subheader("Where pickups start")
        st.caption(
            f"Manhattan is {manhattan / boroughs['trips'].sum():.0%} of pickups. "
            "Click a borough to zoom in."
        )
        plot(charts.treemap(tree))


def page_forecast() -> None:
    st.header("Forecast")
    st.caption(
        "Predicting daily taxi trips from last year, the calendar and the weather. "
        "Tested on two months the model never saw before it is trusted with new days."
    )
    daily, effects = load("forecast_daily"), load("forecast_effects")
    info = manifest()["pipelines"].get("forecast", {})
    m = info.get("metrics", {})
    future = daily[daily["segment"] == "future"]
    snow = effects.set_index("term").loc["snow_in", "effect_pct"]

    c1, c2, c3, c4 = st.columns(4)
    c1.metric("Backtest error", f"{m.get('backtest_mape', 0):.1f}%", help="Average miss per day")
    c2.metric(
        "Simple baseline",
        f"{m.get('baseline_mape', 0):.1f}%",
        help="Same weekday one year earlier, unadjusted",
    )
    c3.metric("Days forecast", f"{len(future)}", help="Days with weather but no taxi data yet")
    c4.metric("Each inch of snow", f"{snow:+.1f}%", help="Change in trips, all else equal")

    with st.container(border=True):
        st.subheader("Actual vs predicted trips")
        st.caption(
            f"Forecast runs {future['date'].min():%b %-d} – {future['date'].max():%b %-d}, "
            "past the newest published taxi file. The shaded band is the 80% range."
        )
        plot(charts.forecast_chart(daily))

    left, right = st.columns([3, 2])
    with left.container(border=True):
        st.subheader("What moves ridership")
        st.caption(
            "Effect on trips with everything else held equal. Lines show the 95% range; "
            "gray bars could be zero."
        )
        plot(charts.effects_chart(effects))
    with right.container(border=True):
        st.subheader("How it works")
        st.markdown(
            f"""
A linear regression on log(trips), refit every day by the pipeline.

- **Starting point:** trips on the same weekday 52 weeks earlier. The model
  gives it a weight of {m.get("last_year_weight", 0):.2f}.
- **Adjusted for:** weekday, federal holidays, Christmas week, summer break
  (July 1 to Labor Day), rain, snow and extreme temperatures.
- **Tested on:** the last {m.get("backtest_days", 61)} days, held out of
  training. It only publishes if it beats the simple baseline.
- **Trained on:** {m.get("train_days", 0)} days. R² {m.get("r_squared", 0):.2f}.
"""
        )


PAGES = {
    "Taxi vs weather": page_join,
    "NYC Taxi": page_taxi,
    "Chart lab": page_lab,
    "Forecast": page_forecast,
    "Weather": page_weather,
    "Pipeline health": page_health,
}

with st.sidebar:
    st.title("Pipeline Dashboard")
    choice = st.selectbox("Pipeline", list(PAGES))
    st.markdown(
        "Public data, cleaned and checked by Python pipelines that run daily.\n\n"
        "Weather data by [Open-Meteo.com](https://open-meteo.com/) (CC BY 4.0). "
        "Trip data from the [NYC TLC](https://www.nyc.gov/site/tlc/about/tlc-trip-record-data.page)."
    )

PAGES[choice]()
