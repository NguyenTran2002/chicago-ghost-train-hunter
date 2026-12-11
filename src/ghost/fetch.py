"""Download the static inputs: the CTA GTFS schedule and the public cta-realtime-archive daily Parquet files.

Both skip what is already on disk. Downloads stream to a temporary file that is renamed only when complete, so an
interrupted run never leaves a half file that a later run would skip. Errors carry the file name and a status,
never the URL (a rule for every HTTP call in this repo, even these keyless ones).
"""
import zipfile
from pathlib import Path

import requests

from ghost.config import DATA_DIR

GTFS_URL = "https://www.transitchicago.com/downloads/sch_data/google_transit.zip"
ARCHIVE_URL = "https://raw.githubusercontent.com/SamEhrlich/cta-realtime-archive/main/positions/{y}/{m}/{date}.parquet"


class FetchError(Exception):
    """A failed download: the target file name and a short reason, never the URL."""


def _download(url: str, target: Path, timeout: float = 60) -> Path:
    target.parent.mkdir(parents=True, exist_ok=True)
    tmp = target.with_name(target.name + ".part")
    failure = None
    try:
        with requests.get(url, stream=True, timeout=timeout) as r:
            if r.status_code != 200:
                failure = f"HTTP {r.status_code}"
            else:
                with open(tmp, "wb") as f:
                    for chunk in r.iter_content(chunk_size=1 << 20):
                        f.write(chunk)
    except requests.RequestException as ex:  # requests errors carry the full URL
        failure = type(ex).__name__
    if failure is not None:
        tmp.unlink(missing_ok=True)
        raise FetchError(f"download of {target.name} failed: {failure}")  # outside except: nothing chained
    tmp.replace(target)
    return target


def fetch_gtfs(dest: Path = DATA_DIR / "gtfs") -> Path:
    """Download the GTFS zip (kept in DATA_DIR/gtfs_zip) and unzip its top-level .txt files into `dest`.
    Skips everything if `dest/trips.txt` exists."""
    dest = Path(dest)
    if (dest / "trips.txt").exists():
        return dest
    zip_path = dest.parent / "gtfs_zip" / "google_transit.zip"
    if not zip_path.exists():
        _download(GTFS_URL, zip_path, timeout=120)
    dest.mkdir(parents=True, exist_ok=True)
    with zipfile.ZipFile(zip_path) as z:
        # trips.txt last: it is the "already fetched" marker, so it must only exist once the rest does
        for name in sorted(z.namelist(), key=lambda n: n == "trips.txt"):
            if "/" in name or "\\" in name or not name.endswith(".txt"):  # flat GTFS files only (no zip-slip)
                continue
            tmp = dest / (name + ".part")
            tmp.write_bytes(z.read(name))
            tmp.replace(dest / name)
    return dest


def fetch_archive(dates: list[str], dest: Path = DATA_DIR / "archive") -> list[Path]:
    """Download the archive's daily Parquet file for each date ("YYYY-MM-DD"), skipping files already present."""
    dest = Path(dest)
    paths = []
    for date in dates:
        y, m, _ = date.split("-")
        target = dest / f"{date}.parquet"
        if not target.exists():
            _download(ARCHIVE_URL.format(y=y, m=m, date=date), target)
        paths.append(target)
    return paths
