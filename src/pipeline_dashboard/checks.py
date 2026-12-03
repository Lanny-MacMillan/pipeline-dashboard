"""Data-quality checks. Every pipeline runs these before it publishes anything.

If any check fails, the pipeline raises DataQualityError and the last good
files stay in place, so the dashboard never shows bad data.
"""

from dataclasses import asdict, dataclass
from datetime import date

import pandas as pd


@dataclass
class CheckResult:
    name: str
    passed: bool
    detail: str

    def to_dict(self) -> dict:
        return asdict(self)


class DataQualityError(Exception):
    def __init__(self, results: list[CheckResult]):
        self.results = results
        failed = [r for r in results if not r.passed]
        super().__init__("; ".join(f"{r.name}: {r.detail}" for r in failed))


def not_empty(df: pd.DataFrame) -> CheckResult:
    return CheckResult("not_empty", len(df) > 0, f"{len(df):,} rows")


def no_nulls(df: pd.DataFrame, columns: list[str]) -> CheckResult:
    counts = {c: int(df[c].isna().sum()) for c in columns}
    bad = {c: n for c, n in counts.items() if n}
    detail = "no nulls" if not bad else ", ".join(f"{c}: {n} null" for c, n in bad.items())
    return CheckResult("no_nulls", not bad, detail)


def unique(df: pd.DataFrame, columns: list[str]) -> CheckResult:
    dupes = int(df.duplicated(subset=columns).sum())
    key = " + ".join(columns)
    return CheckResult(f"unique({key})", dupes == 0, f"{dupes} duplicate rows")


def in_range(df: pd.DataFrame, column: str, low: float, high: float) -> CheckResult:
    values = df[column].dropna()
    bad = int(((values < low) | (values > high)).sum())
    detail = f"all within {low}..{high}" if not bad else f"{bad} rows outside {low}..{high}"
    return CheckResult(f"range({column})", bad == 0, detail)


def no_date_gaps(df: pd.DataFrame, column: str, group: str | None = None) -> CheckResult:
    groups = df.groupby(group) if group else [("all", df)]
    gaps = []
    for name, part in groups:
        days = pd.to_datetime(part[column]).dt.normalize()
        expected = pd.date_range(days.min(), days.max(), freq="D")
        missing = len(expected.difference(days))
        if missing:
            gaps.append(f"{name}: {missing} missing days")
    return CheckResult("no_date_gaps", not gaps, "; ".join(gaps) or "every day present")


def fresh(
    df: pd.DataFrame, column: str, max_age_days: int, today: date | None = None
) -> CheckResult:
    today = today or date.today()
    latest = pd.to_datetime(df[column]).max().date()
    age = (today - latest).days
    ok = age <= max_age_days
    return CheckResult("fresh", ok, f"latest {latest} ({age} days old, limit {max_age_days})")


def custom(name: str, passed: bool, detail: str) -> CheckResult:
    return CheckResult(name, bool(passed), detail)


def enforce(results: list[CheckResult]) -> list[CheckResult]:
    """Raise if any check failed; otherwise hand the results back for the manifest."""
    if not all(r.passed for r in results):
        raise DataQualityError(results)
    return results
