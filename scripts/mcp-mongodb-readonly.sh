#!/usr/bin/env bash
# Launches the MongoDB MCP server for Claude Code, read-only, on the ghost_train database.
# The connection string (MONGODB_URI_READONLY, a user with read access to ghost_train only) is read from the
# repo's git-ignored .env and passed by environment, never as an argument, so it stays out of config files,
# process lists and logs. Pinned version for reproducibility. Needs Node (npx).
set -euo pipefail
here="$(cd "$(dirname "$0")/.." && pwd)"
env_file="$here/.env"
[ -f "$env_file" ] || { echo "missing .env at the repo root (copy .env.example and fill it in)" >&2; exit 1; }
set -a; . "$env_file"; set +a
[ -n "${MONGODB_URI_READONLY:-}" ] || { echo "MONGODB_URI_READONLY is not set in .env" >&2; exit 1; }
export MDB_MCP_CONNECTION_STRING="$MONGODB_URI_READONLY"
export MDB_MCP_READ_ONLY=true
unset MONGODB_URI MONGODB_URI_READONLY CTA_TRAIN_TRACKER_KEY CTA_GTFS_RT_KEY ANTHROPIC_API_KEY ASK_TOKEN
exec npx -y mongodb-mcp-server@3.5.0 --readOnly
