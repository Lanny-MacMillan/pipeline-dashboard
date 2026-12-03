from datetime import date

import pandas as pd

from pipeline_dashboard import taxi


def trip(pickup, minutes=15, distance=2.0, fare=12.0, tip=3.0, total=18.0, payment=1, zone=161):
    pickup = pd.Timestamp(pickup)
    return {
        "tpep_pickup_datetime": pickup,
        "tpep_dropoff_datetime": pickup + pd.Timedelta(minutes=minutes),
        "trip_distance": distance,
        "fare_amount": fare,
        "tip_amount": tip,
        "total_amount": total,
        "payment_type": payment,
        "PULocationID": zone,
    }


def test_cleaning_rules_tag_each_bad_row(tmp_path):
    rows = [
        trip("2026-09-01 08:00"),  # kept
        trip("2026-09-01 09:30", payment=2, tip=0, zone=132),  # kept (cash, no tip)
        trip("2009-01-01 09:00"),  # outside_month
        trip("2026-09-02 08:00", minutes=-5),  # dropoff_before_pickup
        trip("2026-09-02 08:00", minutes=60 * 7),  # trip_over_6_hours
        trip("2026-09-02 08:00", distance=0),  # zero_distance
        trip("2026-09-02 08:00", distance=250),  # distance_over_100_miles
        trip("2026-09-02 08:00", fare=-4),  # non_positive_fare
        trip("2026-09-02 08:00", fare=900),  # fare_over_500
        trip("2026-09-02 08:00", total=0),  # non_positive_total
    ]
    path = tmp_path / "trips.parquet"
    pd.DataFrame(rows).to_parquet(path)

    out = taxi.process_file(path, "2026-09")
    daily, cleaning = out["daily"], out["cleaning"]

    reasons = dict(zip(cleaning["reason"], cleaning["rows"]))
    assert reasons.pop("kept") == 2
    assert reasons == {
        "outside_month": 1,
        "dropoff_before_pickup": 1,
        "trip_over_6_hours": 1,
        "zero_distance": 1,
        "distance_over_100_miles": 1,
        "non_positive_fare": 1,
        "fare_over_500": 1,
        "non_positive_total": 1,
    }
    assert daily["trips"].tolist() == [2]
    # Tip % only averages card trips: 3 / 12 = 25%.
    assert daily["avg_tip_pct"].tolist() == [25.0]


def test_target_months_is_a_sorted_rolling_window():
    assert taxi.target_months(date(2026, 2, 1), count=3) == ["2025-12", "2026-01", "2026-02"]


def test_previous_and_next_month():
    assert taxi.previous_month(date(2026, 1, 15)) == date(2025, 12, 1)
    assert taxi.next_month(date(2026, 12, 1)) == date(2027, 1, 1)


def test_hourly_and_zone_tables_count_only_kept_trips(tmp_path):
    rows = [
        trip("2026-09-01 08:10"),
        trip("2026-09-01 08:40"),
        trip("2026-09-01 17:05", zone=132),
        trip("2026-09-01 17:20", distance=0),  # removed, must not be counted
    ]
    path = tmp_path / "trips.parquet"
    pd.DataFrame(rows).to_parquet(path)

    out = taxi.process_file(path, "2026-09")

    hourly = out["hourly"]
    assert hourly[["hour", "trips"]].values.tolist() == [[8, 2], [17, 1]]
    assert hourly["fare_sum"].tolist() == [24.0, 12.0]

    zones = out["zones"].set_index("zone")
    assert zones.loc["Midtown Center", "trips"] == 2
    assert zones.loc["JFK Airport", "borough"] == "Queens"
    assert zones["trips"].sum() == 3
