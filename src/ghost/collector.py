"""Live collector: poll CTA VehiclePositions every 30 s, keep rail, write Parquet parts and Atlas documents.

Run: `uv run python -m ghost.collector` (under launchd via scripts/collector.sh).
Logs one line per poll to stdout. Never logs URLs, keys, connection strings or exception messages
(requests and pymongo messages can carry the URL or hosts); only exception class names.
"""
import signal
import sys
import time
from datetime import datetime, timezone

from pymongo import MongoClient

from ghost.config import CHICAGO, PART_SECONDS, POLL_SECONDS, env, load_env
from ghost.feed import ChangeFilter, FeedError, fetch_feed, parse_rail_rows
from ghost.live import detect_live_ghosts
from ghost.parquet_sink import ParquetSink
from ghost.store import ensure_schema, write_poll
from ghost.stream import process_poll

LIVE_GHOST_EVERY = 10


def log(msg: str) -> None:
    print(f"{datetime.now(timezone.utc).isoformat(timespec='seconds')} {msg}", flush=True)


def poll_once(key: str, fetch_ts: int, change: ChangeFilter, sink: ParquetSink):
    """One poll: fetch, parse, filter, buffer to Parquet, build the Atlas documents.
    Returns (PollResult, rail vehicles in the feed, rows kept)."""
    try:
        rows = parse_rail_rows(fetch_feed(key), fetch_ts)
    except FeedError as ex:
        log(f"poll failed: status={ex.status} reason={ex.reason}")
        return process_poll(fetch_ts, False, []), 0, 0
    except Exception as ex:  # anything else is still a missed poll, never a crash
        log(f"poll failed: {type(ex).__name__}")
        return process_poll(fetch_ts, False, []), 0, 0
    kept = change.keep(rows)
    sink.add(kept)
    return process_poll(fetch_ts, True, kept), len(rows), len(kept)


def main() -> None:
    load_env()
    key = env("CTA_GTFS_RT_KEY")
    client = MongoClient(env("MONGODB_URI"), serverSelectionTimeoutMS=5000, socketTimeoutMS=10000,
                         connectTimeoutMS=5000, appname="ghost-collector")
    db = client[env("MONGODB_DB")]
    schema_ready = False
    polls_done = 0

    change = ChangeFilter()
    sink = ParquetSink()
    signal.signal(signal.SIGTERM, lambda *_: sys.exit(0))  # SystemExit runs the finally below
    part = int(time.time()) // PART_SECONDS * PART_SECONDS
    log("collector started")
    try:
        while True:
            slot = (int(time.time()) // POLL_SECONDS + 1) * POLL_SECONDS
            time.sleep(max(0.0, slot - time.time()))
            if slot // PART_SECONDS * PART_SECONDS != part:
                try:
                    sink.flush(part)
                except Exception as ex:  # keep the rows buffered and try again at the next boundary
                    log(f"parquet flush failed: {type(ex).__name__}")
                part = slot // PART_SECONDS * PART_SECONDS

            result, n_feed, n_kept = poll_once(key, slot, change, sink)
            log(f"ok={result.health['ok']} rail_vehicles={n_feed} rows_kept={n_kept}")
            try:
                if not schema_ready:
                    ensure_schema(db)
                    schema_ready = True
                write_poll(db, result)
            except Exception as ex:  # Parquet is the durable copy; Atlas misses this poll
                log(f"mongo write failed: {type(ex).__name__}")
            polls_done += 1
            if polls_done % LIVE_GHOST_EVERY == 0:
                try:  # never lets the live panel's numbers break the poll loop
                    today = datetime.fromtimestamp(slot, CHICAGO).strftime("%Y-%m-%d")
                    log(f"live ghost cells: {detect_live_ghosts(db, today, slot, log=log)}")
                except Exception as ex:
                    log(f"live ghosts failed: {type(ex).__name__}")
    except KeyboardInterrupt:
        pass
    finally:
        try:
            path = sink.flush(part)
            log(f"stopped; final part {'written' if path else 'empty'}")
        finally:
            client.close()


if __name__ == "__main__":
    main()
