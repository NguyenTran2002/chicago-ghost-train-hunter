"""Constants and environment loading. Never prints or logs values from `.env`."""
import os
from pathlib import Path
from zoneinfo import ZoneInfo

from dotenv import load_dotenv

REPO_ROOT = Path(__file__).resolve().parents[2]
DATA_DIR = REPO_ROOT / "data"

RAIL_ROUTES: frozenset[str] = frozenset({"Red", "Blue", "Brn", "G", "Org", "P", "Pink", "Y"})
FEED_URL: str = "https://transitdata.transitchicago.com/GtfsRealtime/VehiclePositions.pb"
CHICAGO = ZoneInfo("America/Chicago")
POLL_SECONDS = 30
PART_SECONDS = 600
# The analysis window: service dates of the archived week behind every headline rate (12-04 is partial, 12-11 live).
ANALYSIS_START = "2026-12-05"
ANALYSIS_END = "2026-12-10"


def load_env() -> None:
    """Load the repo-root `.env` into the process environment (existing variables win)."""
    load_dotenv(REPO_ROOT / ".env", override=False)


def env(name: str) -> str:
    """Return an environment variable; a missing one raises KeyError naming the variable only."""
    value = os.environ.get(name)
    if not value:
        raise KeyError(f"environment variable {name} is not set")
    return value
