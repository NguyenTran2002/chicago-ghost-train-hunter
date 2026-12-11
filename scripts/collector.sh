#!/bin/sh
# Run the live collector for launchd, keeping the Mac awake (idle and system sleep) while it runs.
# caffeinate and uv both forward SIGTERM, so the collector flushes its last Parquet part on stop.
export PATH="$HOME/.local/bin:/opt/homebrew/bin:/usr/local/bin:/usr/bin:/bin:$PATH"
cd "$(dirname "$0")/.." || exit 1
exec caffeinate -i -s uv run python -m ghost.collector
