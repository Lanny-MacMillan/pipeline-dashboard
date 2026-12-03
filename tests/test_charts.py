import pandas as pd

from pipeline_dashboard import charts


def hourly_rows():
    # Two Mondays and one Tuesday.
    return pd.DataFrame(
        {
            "date": pd.to_datetime(["2026-09-07", "2026-09-07", "2026-09-14", "2026-09-08"]),
            "hour": [8, 17, 8, 8],
            "trips": [100, 50, 300, 40],
            "fare_sum": [1000.0, 1000.0, 3000.0, 400.0],
        }
    )


def test_weekday_hour_averages_over_days_seen():
    m = charts.weekday_hour(hourly_rows())
    assert m.shape == (7, 24)
    assert m.loc["Mon", 8] == 200  # (100 + 300) / 2 Mondays
    assert m.loc["Mon", 17] == 25
    assert m.loc["Tue", 8] == 40
    assert m.loc["Sun"].sum() == 0


def test_hour_profile_trips_per_day_and_fare():
    p = charts.hour_profile(hourly_rows()).set_index("hour")
    assert p.loc[8, "trips"] == round(440 / 3)
    assert p.loc[8, "avg_fare"] == round(4400 / 440, 2)
    assert p.loc[17, "avg_fare"] == 20.0


def test_cleaning_flow_groups_small_reasons():
    cleaning = pd.DataFrame(
        {
            "reason": [
                "kept",
                "zero_distance",
                "non_positive_fare",
                "fare_over_500",
                "outside_month",
            ],
            "rows": [900, 50, 30, 15, 5],
        }
    )
    flow = charts.cleaning_flow(cleaning, top=2)
    assert flow["raw"] == 1000 and flow["kept"] == 900 and flow["removed"] == 100
    assert flow["reasons"] == [("Zero distance", 50), ("Fare ≤ $0", 30)]
    assert flow["other"] == (2, 20)


def test_zone_tree_totals_add_up():
    zones = pd.DataFrame(
        {
            "borough": ["Manhattan", "Manhattan", "Manhattan", "Queens"],
            "zone": ["A", "B", "C", "JFK"],
            "trips": [50, 30, 5, 20],
        }
    )
    tree = charts.zone_tree(zones, top=2).set_index("id")
    assert tree.loc["all", "trips"] == 105
    assert tree.loc["Manhattan", "trips"] == 85
    assert tree.loc["Manhattan/other", "trips"] == 5
    assert "Queens/JFK" not in tree.index  # only the top 2 zones are named
    children = tree[tree["parent"] == "Manhattan"]["trips"].sum()
    assert children == tree.loc["Manhattan", "trips"]


def test_calendar_grid_puts_mondays_on_top():
    daily = pd.DataFrame(
        {"date": pd.date_range("2026-09-02", periods=8), "trips": range(8)}  # starts on a Wed
    )
    x, z, _ = charts.calendar_grid(daily, "trips")
    assert len(x) == 2 and x[0] == pd.Timestamp("2026-08-31")
    assert z[0][0] is None and z[2][0] == 0  # Wed in row 2
    assert z[0][1] == 5  # the next Monday
