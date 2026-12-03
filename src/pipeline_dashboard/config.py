"""Settings shared by every pipeline. Add a city here and the weather pipeline picks it up."""

from dataclasses import dataclass
from pathlib import Path

REPO_ROOT = Path(__file__).resolve().parents[2]
DATA_DIR = REPO_ROOT / "data"


@dataclass(frozen=True)
class City:
    key: str
    name: str
    latitude: float
    longitude: float
    timezone: str


CITIES = [
    City("nyc", "New York", 40.7128, -74.0060, "America/New_York"),
    City("chicago", "Chicago", 41.8781, -87.6298, "America/Chicago"),
    City("dallas", "Dallas", 32.7767, -96.7970, "America/Chicago"),
    City("seattle", "Seattle", 47.6062, -122.3321, "America/Los_Angeles"),
]

# Weather history starts here; the archive API serves it in one call per city.
WEATHER_START = "2024-01-01"

# How many monthly taxi files to keep. Each raw file is ~65 MB, but only small
# daily aggregates are stored, so the published data stays tiny. Two years lets
# the forecast see every month at least once before it is tested on it.
TAXI_MONTHS = 24

# Which city's weather the taxi join uses.
TAXI_CITY = "nyc"

# A day counts as "rainy" at or above this much precipitation (inches).
RAINY_DAY_INCHES = 0.1
