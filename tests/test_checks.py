from datetime import date

import pandas as pd
import pytest

from pipeline_dashboard import checks


def frame(**cols):
    return pd.DataFrame(cols)


def test_no_nulls_reports_columns():
    r = checks.no_nulls(frame(a=[1, None], b=[1, 2]), ["a", "b"])
    assert not r.passed and "a: 1 null" in r.detail


def test_unique_flags_duplicates():
    assert not checks.unique(frame(k=[1, 1, 2]), ["k"]).passed
    assert checks.unique(frame(k=[1, 2, 3]), ["k"]).passed


def test_in_range():
    assert checks.in_range(frame(x=[0, 5, 10]), "x", 0, 10).passed
    assert not checks.in_range(frame(x=[-1, 5]), "x", 0, 10).passed


def test_no_date_gaps_per_group():
    df = frame(
        city=["a", "a", "b", "b"],
        date=pd.to_datetime(["2026-01-01", "2026-01-02", "2026-01-01", "2026-01-03"]),
    )
    r = checks.no_date_gaps(df, "date", group="city")
    assert not r.passed and "b: 1 missing" in r.detail


def test_fresh():
    df = frame(date=pd.to_datetime(["2026-01-10"]))
    assert checks.fresh(df, "date", 5, today=date(2026, 1, 12)).passed
    assert not checks.fresh(df, "date", 5, today=date(2026, 2, 1)).passed


def test_enforce_raises_with_results():
    results = [checks.custom("ok", True, ""), checks.custom("bad", False, "broken")]
    with pytest.raises(checks.DataQualityError) as err:
        checks.enforce(results)
    assert "bad: broken" in str(err.value) and err.value.results == results
