#!/bin/sh
# Keep the collector running: restart it 10 s after any exit. Stop with: kill "$(cat data/collector.pid)"
cd "$(dirname "$0")/.." || exit 1
echo $$ > data/collector.pid
child=""
trap 'echo "$(date -u +%FT%TZ) supervisor stopping"; [ -n "$child" ] && kill -TERM "$child" && wait "$child"; rm -f data/collector.pid; exit 0' TERM INT
while :; do
  sh scripts/collector.sh &
  child=$!
  wait "$child"
  echo "$(date -u +%FT%TZ) collector exited ($?); restarting in 10 s"
  sleep 10
done
