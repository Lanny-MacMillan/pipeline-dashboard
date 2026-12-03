"""Run the pipelines and record each outcome in data/manifest.json.

    uv run run-pipelines                 # all of them
    uv run run-pipelines --only weather  # just one

A failed pipeline leaves its last good files untouched; the manifest records the
failure so the dashboard can show it, and the process exits non-zero so the
scheduled GitHub Action is marked failed.
"""

import argparse
import sys
import time
import traceback
from datetime import UTC, datetime

from . import forecast, taxi, taxi_weather, weather
from .checks import DataQualityError
from .config import DATA_DIR
from .io import read_json, write_json

MANIFEST = DATA_DIR / "manifest.json"

# Order matters: the join reads the first two, and the forecast reads the join.
PIPELINES = {
    "weather": weather.run,
    "taxi": taxi.run,
    "taxi_weather": taxi_weather.run,
    "forecast": forecast.run,
}


def now() -> str:
    return datetime.now(UTC).isoformat(timespec="seconds")


def run_one(name: str, previous: dict) -> dict:
    started = time.monotonic()
    entry = {"last_run": now()}
    try:
        entry |= PIPELINES[name]()
        entry |= {"status": "success", "last_success": entry["last_run"]}
    except DataQualityError as e:
        entry |= {
            "status": "failed",
            "error": f"Data checks failed: {e}",
            "checks": [r.to_dict() for r in e.results],
        }
    except Exception as e:  # noqa: BLE001 - any failure is recorded, not fatal to other pipelines
        traceback.print_exc()
        entry |= {"status": "failed", "error": f"{type(e).__name__}: {e}"}
    if entry["status"] == "failed":
        # Keep describing the data that is still published.
        for key in ("last_success", "rows", "covers", "source"):
            if key in previous and key not in entry:
                entry[key] = previous[key]
    entry["duration_s"] = round(time.monotonic() - started, 1)
    return entry


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--only", choices=PIPELINES, action="append")
    args = parser.parse_args(argv)

    manifest = read_json(MANIFEST)
    manifest.setdefault("pipelines", {})
    failed = []
    for name in args.only or PIPELINES:
        print(f"-> {name} ...", flush=True)
        entry = run_one(name, manifest["pipelines"].get(name, {}))
        manifest["pipelines"][name] = entry
        print(f"   {entry['status']} in {entry['duration_s']}s", entry.get("error", ""), flush=True)
        if entry["status"] != "success":
            failed.append(name)

    manifest["generated_at"] = now()
    write_json(manifest, MANIFEST)
    return 1 if failed else 0


if __name__ == "__main__":
    sys.exit(main())
