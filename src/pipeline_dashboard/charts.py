"""Plotly figures for the Chart lab page, plus the small reshaping each one needs."""

import pandas as pd
import plotly.graph_objects as go

from .theme import COLORS, FONT, SCALE

DAYS = ["Mon", "Tue", "Wed", "Thu", "Fri", "Sat", "Sun"]
HOURS = list(range(24))

REASON_LABELS = {
    "zero_distance": "Zero distance",
    "non_positive_fare": "Fare ≤ $0",
    "dropoff_before_pickup": "Dropoff before pickup",
    "trip_over_6_hours": "Over 6 hours",
    "distance_over_100_miles": "Over 100 miles",
    "non_positive_total": "Total ≤ $0",
    "fare_over_500": "Fare over $500",
    "outside_month": "Outside the month",
    "missing_timestamp": "Missing timestamp",
}


def hour_label(h: int) -> str:
    return f"{12 if h % 12 == 0 else h % 12}{'am' if h < 12 else 'pm'}"


def fmt_count(n: float) -> str:
    if n >= 1e6:
        return f"{n / 1e6:.2f}M"
    if n >= 1e3:
        return f"{n / 1e3:.1f}k"
    return f"{n:,.0f}"


def rgba(hex_color: str, alpha: float) -> str:
    h = hex_color.lstrip("#")
    r, g, b = (int(h[i : i + 2], 16) for i in (0, 2, 4))
    return f"rgba({r},{g},{b},{alpha})"


# ---------------------------------------------------------------- reshaping


def weekday_hour(hourly: pd.DataFrame) -> pd.DataFrame:
    """Average trips per weekday x hour. Rows Mon..Sun, columns 0..23."""
    df = hourly.assign(weekday=hourly["date"].dt.day_of_week)
    days_seen = df.groupby("weekday")["date"].nunique()
    totals = df.pivot_table(index="weekday", columns="hour", values="trips", aggfunc="sum")
    totals = totals.reindex(index=range(7), columns=HOURS, fill_value=0).fillna(0)
    avg = totals.div(days_seen, axis=0).round(0)
    avg.index = DAYS
    return avg


def hour_profile(hourly: pd.DataFrame) -> pd.DataFrame:
    """Average trips per day and average fare for each hour of the day."""
    days = hourly["date"].nunique()
    g = hourly.groupby("hour")[["trips", "fare_sum"]].sum().reindex(HOURS, fill_value=0)
    return pd.DataFrame(
        {
            "hour": HOURS,
            "trips": (g["trips"] / days).round(0).to_numpy(),
            "avg_fare": (g["fare_sum"] / g["trips"]).round(2).to_numpy(),
        }
    )


def cleaning_flow(cleaning: pd.DataFrame, top: int = 3) -> dict:
    """Totals for the Sankey: kept, the biggest removal reasons, and the rest grouped."""
    totals = cleaning.groupby("reason")["rows"].sum()
    kept = int(totals.get("kept", 0))
    removed = totals.drop("kept", errors="ignore").sort_values(ascending=False)
    big = removed.head(top)
    rest = removed.iloc[top:]
    return {
        "raw": kept + int(removed.sum()),
        "kept": kept,
        "removed": int(removed.sum()),
        "reasons": [(REASON_LABELS.get(r, r), int(v)) for r, v in big.items()],
        "other": (len(rest), int(rest.sum())),
    }


def zone_tree(zones: pd.DataFrame, top: int = 12) -> pd.DataFrame:
    """Rows for a borough > zone treemap: top zones by name, the rest grouped per borough."""
    by_zone = zones.groupby(["borough", "zone"], as_index=False)["trips"].sum()
    by_zone = by_zone.sort_values("trips", ascending=False)
    named = by_zone.head(top)
    boroughs = by_zone.groupby("borough", as_index=False)["trips"].sum()
    other = boroughs.merge(
        named.groupby("borough", as_index=False)["trips"].sum(),
        on="borough",
        how="inner",
        suffixes=("", "_named"),
    )
    other = other.assign(zone="Other zones", trips=other["trips"] - other["trips_named"])
    rows = [
        pd.DataFrame({"id": ["all"], "label": ["All pickups"], "parent": [""]}).assign(
            trips=int(boroughs["trips"].sum()), kind="root"
        ),
        boroughs.assign(id=boroughs["borough"], label=boroughs["borough"], parent="all").assign(
            kind="borough"
        ),
        named.assign(
            id=named["borough"] + "/" + named["zone"], label=named["zone"], parent=named["borough"]
        ).assign(kind="zone"),
        other.assign(
            id=other["borough"] + "/other", label=other["zone"], parent=other["borough"]
        ).assign(kind="other"),
    ]
    cols = ["id", "label", "parent", "trips", "kind"]
    return pd.concat([r[cols] for r in rows], ignore_index=True)


def calendar_grid(daily: pd.DataFrame, metric: str) -> tuple[list, list, list]:
    """A 7 x weeks grid (Mon on top) of one daily metric, plus hover text."""
    df = daily.sort_values("date").reset_index(drop=True)
    first = df["date"].iloc[0]
    offset = first.day_of_week
    weeks = -(-(len(df) + offset) // 7)
    z = [[None] * weeks for _ in range(7)]
    text = [[""] * weeks for _ in range(7)]
    for i, row in df.iterrows():
        k = i + offset
        z[k % 7][k // 7] = row[metric]
        text[k % 7][k // 7] = row["date"].strftime("%a %b %-d, %Y")
    x = [(first - pd.Timedelta(days=offset) + pd.Timedelta(weeks=w)) for w in range(weeks)]
    return x, z, text


# ---------------------------------------------------------------- figures


def _scene_axis(title: str, **extra) -> dict:
    return {
        "title": {"text": title, "font": {"size": 11, "color": COLORS["muted"]}},
        "gridcolor": COLORS["grid"],
        "zerolinecolor": COLORS["grid"],
        "linecolor": COLORS["border"],
        "showbackground": True,
        "backgroundcolor": COLORS["surface"],
        "tickfont": {"size": 10, "color": COLORS["muted"]},
        **extra,
    }


def surface(matrix: pd.DataFrame, three_d: bool = True) -> go.Figure:
    custom = [[hour_label(h) for h in HOURS] for _ in matrix.index]
    hover = "%{y} %{customdata}<br><b>%{z:,} trips</b><extra></extra>"
    if three_d:
        fig = go.Figure(
            go.Surface(
                z=matrix.values,
                x=HOURS,
                y=list(matrix.index),
                customdata=custom,
                colorscale=SCALE,
                showscale=False,
                hovertemplate=hover,
                contours={"z": {"show": True, "usecolormap": True, "project": {"z": False}}},
                lighting={"ambient": 0.75, "diffuse": 0.6, "specular": 0.15, "roughness": 0.6},
            )
        )
        fig.update_layout(
            height=540,
            margin={"l": 0, "r": 0, "t": 0, "b": 0},
            scene={
                "xaxis": _scene_axis(
                    "Hour", tickvals=[0, 6, 12, 18, 23], ticktext=["12a", "6a", "12p", "6p", "11p"]
                ),
                "yaxis": _scene_axis(""),
                "zaxis": _scene_axis("Trips", tickformat="~s"),
                "camera": {"eye": {"x": 1.3, "y": -1.25, "z": 0.7}, "center": {"z": -0.12}},
                "aspectratio": {"x": 1.8, "y": 1, "z": 0.62},
            },
        )
        return fig
    fig = go.Figure(
        go.Heatmap(
            z=matrix.values,
            x=HOURS,
            y=list(matrix.index),
            customdata=custom,
            colorscale=SCALE,
            showscale=False,
            hovertemplate=hover,
            xgap=2,
            ygap=2,
        )
    )
    fig.update_layout(
        height=420,
        xaxis={
            "tickvals": list(range(0, 24, 3)),
            "ticktext": [hour_label(h) for h in range(0, 24, 3)],
            "showgrid": False,
        },
        yaxis={"autorange": "reversed", "showgrid": False},
    )
    return fig


def sankey(flow: dict) -> go.Figure:
    warm, accent = COLORS["warm"], COLORS["accent"]
    count, other = flow["other"]
    labels = [
        f"Raw rows {fmt_count(flow['raw'])}",
        f"Kept {fmt_count(flow['kept'])}",
        f"Removed {fmt_count(flow['removed'])}",
        *[f"{name} {fmt_count(v)}" for name, v in flow["reasons"]],
    ]
    targets = list(range(3, 3 + len(flow["reasons"])))
    values = [v for _, v in flow["reasons"]]
    if count:
        labels.append(f"{count} other rules {fmt_count(other)}")
        targets.append(len(labels) - 1)
        values.append(other)
    # Fixed positions: removed rows branch off a third of the way across, so its label
    # sits clear of the reason labels in the last column.
    n_reasons = len(labels) - 3
    xs = [0.001, 0.999, 0.3] + [0.999] * n_reasons
    ys = [0.45, 0.36, 0.9] + [0.76 + 0.23 * i / max(n_reasons - 1, 1) for i in range(n_reasons)]
    fig = go.Figure(
        go.Sankey(
            arrangement="fixed",
            valueformat=",",
            node={
                "label": labels,
                "pad": 18,
                "thickness": 12,
                "line": {"width": 0},
                "x": xs,
                "y": ys,
                "color": [COLORS["faint"], accent] + [warm] * (len(labels) - 2),
                "hovertemplate": "%{label}<extra></extra>",
            },
            link={
                "source": [0, 0] + [2] * len(targets),
                "target": [1, 2, *targets],
                "value": [flow["kept"], flow["removed"], *values],
                "color": [rgba(accent, 0.28), rgba(warm, 0.28)] + [rgba(warm, 0.2)] * len(targets),
                "hovertemplate": "%{source.label} → %{target.label}<br>"
                "<b>%{value:,} rows</b><extra></extra>",
            },
        )
    )
    fig.update_layout(
        height=400,
        margin={"l": 8, "r": 8, "t": 12, "b": 12},
        font={"family": FONT, "size": 11, "color": COLORS["text"]},
    )
    return fig


CALENDAR_METRICS = {
    "Trips": ("trips", "%{z:,} trips"),
    "Fare": ("avg_fare", "$%{z:.2f} avg fare"),
    "Tip %": ("avg_tip_pct", "%{z:.1f}% avg card tip"),
}


def calendar(daily: pd.DataFrame, label: str) -> go.Figure:
    column, value_fmt = CALENDAR_METRICS[label]
    x, z, text = calendar_grid(daily, column)
    fig = go.Figure(
        go.Heatmap(
            z=z,
            x=x,
            y=DAYS,
            text=text,
            colorscale=SCALE,
            showscale=False,
            xgap=2,
            ygap=2,
            hoverongaps=False,
            hovertemplate=f"%{{text}}<br><b>{value_fmt}</b><extra></extra>",
        )
    )
    fig.update_layout(
        height=300,
        margin={"l": 40, "r": 12, "t": 8, "b": 36},
        xaxis={"type": "date", "tickformat": "%b", "dtick": "M1", "showgrid": False},
        yaxis={"autorange": "reversed", "showgrid": False},
    )
    return fig


def polar_clock(profile: pd.DataFrame) -> go.Figure:
    fig = go.Figure(
        go.Barpolar(
            r=profile["trips"],
            theta=[h * 15 + 7.5 for h in profile["hour"]],
            width=[13] * len(profile),
            customdata=list(zip([hour_label(h) for h in profile["hour"]], profile["avg_fare"])),
            marker={
                "color": profile["avg_fare"],
                "colorscale": SCALE,
                "line": {"width": 0},
                "colorbar": {
                    "title": {"text": "Avg fare", "font": {"size": 11}},
                    "tickprefix": "$",
                    "thickness": 8,
                    "len": 0.7,
                    "x": 1.12,
                    "outlinewidth": 0,
                    "tickfont": {"size": 10},
                },
            },
            hovertemplate="<b>%{customdata[0]}</b><br>%{r:,} trips per day<br>"
            "Avg fare $%{customdata[1]:.2f}<extra></extra>",
        )
    )
    fig.update_layout(
        height=380,
        margin={"l": 56, "r": 70, "t": 24, "b": 24},
        polar={
            "bgcolor": "rgba(0,0,0,0)",
            "angularaxis": {
                "direction": "clockwise",
                "rotation": 90,
                "tickvals": [0, 90, 180, 270],
                "ticktext": ["12am", "6am", "12pm", "6pm"],
                "gridcolor": COLORS["grid"],
                "linecolor": COLORS["border"],
            },
            "radialaxis": {
                "gridcolor": COLORS["grid"],
                "linecolor": COLORS["border"],
                "tickfont": {"color": COLORS["faint"], "size": 9},
                "tickformat": "~s",
                "angle": 90,
                "showline": False,
            },
        },
    )
    return fig


def treemap(tree: pd.DataFrame) -> go.Figure:
    top = tree.loc[tree["kind"] == "zone", "trips"].max()
    colors = []
    for kind, trips in zip(tree["kind"], tree["trips"]):
        if kind == "root":
            colors.append(COLORS["surface"])
        elif kind == "borough":
            colors.append(COLORS["subtle"])
        elif kind == "other":
            colors.append(rgba(COLORS["faint"], 0.35))
        else:
            colors.append(rgba(COLORS["accent"], 0.35 + 0.65 * trips / top))
    fig = go.Figure(
        go.Treemap(
            ids=tree["id"],
            labels=tree["label"],
            parents=tree["parent"],
            values=tree["trips"],
            branchvalues="total",
            maxdepth=3,
            marker={
                "colors": colors,
                "line": {"width": 1, "color": COLORS["surface"]},
                "pad": {"t": 22, "l": 3, "r": 3, "b": 3},
            },
            textfont={"family": FONT, "color": COLORS["text"]},
            pathbar={"visible": True, "textfont": {"color": COLORS["muted"]}},
            texttemplate="<b>%{label}</b><br>%{value:.3s}",
            hovertemplate="<b>%{label}</b><br>%{value:,} trips<br>"
            "%{percentRoot:.1%} of all<extra></extra>",
        )
    )
    fig.update_layout(height=380, margin={"l": 8, "r": 8, "t": 28, "b": 8})
    return fig


# ---------------------------------------------------------------- forecast


def forecast_chart(daily: pd.DataFrame) -> go.Figure:
    """Actual vs predicted trips, with the prediction band, backtest and future marked."""
    accent, warm = COLORS["accent"], COLORS["warm"]
    shown = daily[daily["date"] >= daily["date"].max() - pd.Timedelta(days=240)]
    backtest = shown[shown["segment"] == "backtest"]
    future = shown[shown["segment"] == "future"]
    modeled = shown[shown["segment"] != "fit"]
    fig = go.Figure()
    fig.add_trace(
        go.Scatter(
            x=pd.concat([modeled["date"], modeled["date"][::-1]]),
            y=pd.concat([modeled["upper"], modeled["lower"][::-1]]),
            fill="toself",
            fillcolor=rgba(accent, 0.14),
            line={"width": 0},
            hoverinfo="skip",
            name="80% range",
        )
    )
    fig.add_trace(
        go.Scatter(
            x=shown["date"],
            y=shown["actual"],
            mode="lines",
            line={"color": COLORS["muted"], "width": 1.4},
            name="Actual",
            hovertemplate="%{x|%a %b %-d}<br>Actual <b>%{y:,.0f}</b><extra></extra>",
        )
    )
    for part, dash, name in [(backtest, "solid", "Backtest"), (future, "dot", "Forecast")]:
        fig.add_trace(
            go.Scatter(
                x=part["date"],
                y=part["predicted"],
                mode="lines",
                line={"color": accent, "width": 2, "dash": dash},
                name=name,
                customdata=part[["lower", "upper"]],
                hovertemplate="%{x|%a %b %-d}<br>" + name + " <b>%{y:,.0f}</b><br>"
                "range %{customdata[0]:,.0f} – %{customdata[1]:,.0f}<extra></extra>",
            )
        )
    for part, label in [(backtest, "Backtest: model never saw these days"), (future, "Forecast")]:
        if len(part):
            fig.add_vrect(
                x0=part["date"].min(),
                x1=part["date"].max(),
                fillcolor=rgba(warm if label == "Forecast" else accent, 0.05),
                line_width=0,
                annotation_text=label,
                annotation_position="top left",
                annotation_font={"size": 11, "color": COLORS["muted"]},
            )
    fig.update_layout(
        height=420,
        hovermode="x unified",
        legend={"orientation": "h", "x": 0, "y": -0.12},
        yaxis={"tickformat": "~s", "rangemode": "tozero"},
        margin={"l": 48, "r": 16, "t": 28, "b": 40},
    )
    return fig


def effects_chart(effects: pd.DataFrame) -> go.Figure:
    """Each model effect as a percent change, with its 95% range."""
    df = effects.iloc[::-1]
    clear = (df["low_pct"] > 0) | (df["high_pct"] < 0)
    colors = [
        (COLORS["accent"] if v > 0 else COLORS["warm"]) if c else COLORS["faint"]
        for v, c in zip(df["effect_pct"], clear)
    ]
    fig = go.Figure(
        go.Bar(
            x=df["effect_pct"],
            y=df["label"],
            orientation="h",
            marker={"color": colors},
            error_x={
                "type": "data",
                "symmetric": False,
                "array": df["high_pct"] - df["effect_pct"],
                "arrayminus": df["effect_pct"] - df["low_pct"],
                "color": COLORS["muted"],
                "thickness": 1,
                "width": 4,
            },
            customdata=df[["low_pct", "high_pct"]],
            hovertemplate="<b>%{y}</b><br>%{x:+.1f}% trips<br>"
            "95% range %{customdata[0]:+.1f}% to %{customdata[1]:+.1f}%<extra></extra>",
        )
    )
    fig.add_vline(x=0, line_color=COLORS["border"], line_width=1)
    fig.update_layout(
        height=340,
        xaxis={"ticksuffix": "%", "zeroline": False},
        yaxis={"showgrid": False},
        margin={"l": 8, "r": 16, "t": 8, "b": 32},
        bargap=0.35,
    )
    fig.update_yaxes(automargin=True)
    return fig
