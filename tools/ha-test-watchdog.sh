#!/usr/bin/env bash
# Watchdog für den HA-Test-Server (Docker-Variante): wartet MAX_SECONDS und
# stoppt danach Container + BLE-Brücke, falls die Start-Zeit aktuell genug ist.
#
# Wird von tools/ha-test-server-docker.sh (setup_watchdog) in neuer Session
# (via tools/detach.py) gestartet, damit er auch überlebt, wenn die
# aufrufende Shell-Suite abgeräumt wird.
#
# Argumente: <start_epoch_file> <watchdog_log> <name> <max_seconds> <bridge_pidfile> <bridge_port>
set -u

DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
export PATH="${HOME}/.docker/bin:${PATH}"
DOCKER="docker"

STARTFILE="${1:?start-epoch}"
LOG="${2:?watchdog-log}"
NAME="${3:?container-name}"
MAX_SECONDS="${4:?max-seconds}"
BRIDGE_PIDFILE="${5:?bridge-pidfile}"

sleep "$MAX_SECONDS"
if [ -f "$STARTFILE" ]; then
  S=$(( $(date +%s) - $(cat "$STARTFILE") ))
  if [ $(( MAX_SECONDS - S )) -le 5 ]; then
    echo "$(date '+%Y-%m-%d %H:%M:%S') Watchdog: $((MAX_SECONDS / 60))-Min-Limit erreicht, Container und BLE-Brücke werden gestoppt." >> "$LOG"
    "$DOCKER" stop "$NAME" >/dev/null 2>&1
    if [ -f "$BRIDGE_PIDFILE" ]; then
      BP="$(cat "$BRIDGE_PIDFILE" 2>/dev/null)"
      [ -n "$BP" ] && kill "$BP" 2>/dev/null
      rm -f "$BRIDGE_PIDFILE"
    fi
  fi
fi
exit 0
