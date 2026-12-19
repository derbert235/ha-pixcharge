#!/usr/bin/env bash
# HA-Test-Server (Docker-Variante): Container "ha-test-server" in Docker Desktop.
#
#   ./tools/ha-test-server-docker.sh start    startet den Container (Auto-Stop nach 30 Min.)
#   ./tools/ha-test-server-docker.sh stop     stoppt Container + Watchdog
#   ./tools/ha-test-server-docker.sh status   zeigt Status
#   ./tools/ha-test-server-docker.sh sync     spiegelt die aktuelle Integration in den Container
#
# Der Container bekommt IMMER den neuesten Quellstand: Bei jedem "start" (und bei
# "sync") wird custom_components/pixcharge/ nach .ha-test-docker/custom_components/
# gespiegelt; läuft der Container, wird er neu gestartet, damit HA den Code lädt.
#
# UI:  http://127.0.0.1:8124   |   MCP: http://127.0.0.1:8124/api/mcp
#
# Bluetooth: Der Container hat keinen Zugriff auf das Mac-BT, deshalb startet
# das Script gleichzeitig die BLE-Brücke (tools/pixcharge_bridge.py, Port 8090)
# im Projekt-venv .venv-bridge — der Container spricht sie über
# host.docker.internal:8090 an (bridge_url in der pixcharge-Entry).

set -u

DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
export PATH="${HOME}/.docker/bin:${PATH}"   # docker-credential-desktop muss findbar sein
DOCKER="docker"
COMPOSE_FILE="$DIR/docker/ha-test-server.yml"
PORT=8124
MAX_SECONDS="${HA_TEST_MAX_SECONDS:-1800}"   # 30 Minuten
WD_PIDFILE="$DIR/.ha-test-docker/.watchdog.pid"
STARTFILE="$DIR/.ha-test-docker/.start-epoch"
NAME="ha-test-server"
BRIDGE_PORT="${PIXCARGE_BRIDGE_PORT:-8090}"
BRIDGE_PY="$DIR/.venv-bridge/bin/python"
BRIDGE_SCRIPT="$DIR/tools/pixcharge_bridge.py"
BRIDGE_PIDFILE="$DIR/.ha-test-docker/.bridge.pid"
BRIDGE_LOG="$DIR/.ha-test-docker/bridge.log"

have_docker() {
  [ -x "$DOCKER" ] || return 1
  "$DOCKER" info >/dev/null 2>&1
}

is_running() {
  have_docker || return 1
  "$DOCKER" ps --filter "name=^${NAME}$" --filter status=running --format '{{.Names}}' 2>/dev/null | grep -q "$NAME"
}

port_in_use() {
  lsof -nP -iTCP:"$PORT" -sTCP:LISTEN 2>/dev/null | grep -v "$NAME" | grep -q . && return 0
  return 1
}

bridge_running() {
  [ -f "$BRIDGE_PIDFILE" ] || return 1
  local pid
  pid="$(cat "$BRIDGE_PIDFILE" 2>/dev/null)"
  [ -n "$pid" ] && kill -0 "$pid" 2>/dev/null
}

start_bridge() {
  if bridge_running; then
    return 0
  fi
  if [ ! -x "$BRIDGE_PY" ]; then
    echo "⚠️  BLE-Brücke übersprungen: .venv-bridge fehlt."
    echo "   Anlegen mit:  python3 -m venv .venv-bridge && .venv-bridge/bin/pip install bleak aiohttp"
    return 1
  fi
  # In eigener Session (detach.py), damit SIGTERM gegen die Prozessgruppe der
  # aufrufenden Shell die Brücke nicht mitnimmt. PID bleibt erhalten (execv).
  nohup "$BRIDGE_PY" "$DIR/tools/detach.py" "$BRIDGE_PY" "$BRIDGE_SCRIPT" --address auto --port "$BRIDGE_PORT" \
    >> "$BRIDGE_LOG" 2>&1 &
  echo $! > "$BRIDGE_PIDFILE"
  disown
  # Kurzes Anlaufen abwarten
  for _ in 1 2 3 4 5 6 7 8 9 10; do
    if curl -s -m 2 -o /dev/null "http://127.0.0.1:${BRIDGE_PORT}/health"; then
      echo "✅ BLE-Brücke läuft auf Port $BRIDGE_PORT (http://host.docker.internal:$BRIDGE_PORT aus dem Container)."
      return 0
    fi
    sleep 1
  done
  echo "⚠️  BLE-Brücke antwortet noch nicht (Log: .ha-test-docker/bridge.log)."
  return 1
}

stop_bridge() {
  if bridge_running; then
    kill "$(cat "$BRIDGE_PIDFILE")" 2>/dev/null
    echo "BLE-Brücke gestoppt."
  fi
  rm -f "$BRIDGE_PIDFILE"
}

sync_integration() {
  local SRC="$DIR/custom_components/pixcharge"
  local DST="$DIR/.ha-test-docker/custom_components/pixcharge"
  local VERSION
  mkdir -p "$DST"
  rsync -a --delete --exclude '__pycache__' --exclude '.DS_Store' "$SRC/" "$DST/" || {
    echo "❌ Sync der Integration fehlgeschlagen (rsync)."
    return 1
  }
  VERSION="$(sed -n 's/.*"version"[[:space:]]*:[[:space:]]*"\([^"]*\)".*/\1/p' "$SRC/manifest.json" | head -1)"
  echo "✅ Integration synchronisiert: v${VERSION} → .ha-test-docker/custom_components/pixcharge"
  if is_running; then
    echo "   Container wird neu gestartet, damit HA den neuen Code lädt …"
    local ok=0
    for _ in 1 2 3; do
      if "$DOCKER" restart "$NAME" >/dev/null 2>&1; then ok=1; break; fi
      sleep 3
    done
    if [ "$ok" -ne 1 ]; then
      echo "⚠️  Container-Restart fehlgeschlagen (Docker-Daemon träge?). Die neuen Dateien liegen im"
      echo "   Config-Ordner, der laufende HA-Prozess benutzt aber noch den alten Stand."
      echo "   Nochmal versuchen:  $0 sync"
      return 1
    fi
    for _ in $(seq 1 30); do
      if curl -s -m 2 -o /dev/null "http://127.0.0.1:${PORT}/api/"; then
        echo "✅ HA ist wieder hoch — Integration v${VERSION} aktiv."
        break
      fi
      sleep 2
    done
  else
    echo "   (Container läuft gerade nicht — der neue Stand wird beim Start geladen.)"
  fi
  return 0
}

setup_watchdog() {
  # Zeitepunkt setzen + Watchdog neu starten (idempotent).
  # Der Watchdog läuft in eigener Session (detach.py) und leitet seine Ausgabe
  # nach /dev/null ab: Er überlebt das Abräumen der aufrufenden Shell-Suite
  # (SIGTERM an die Prozessgruppe) und hält am Ende die 30-Min-Garantie.
  date +%s > "$STARTFILE"
  if [ -f "$WD_PIDFILE" ]; then
    OLD=$(cat "$WD_PIDFILE" 2>/dev/null)
    [ -n "$OLD" ] && kill "$OLD" 2>/dev/null
  fi
  local DETACH_PY="$BRIDGE_PY"
  [ -x "$DETACH_PY" ] || DETACH_PY="/usr/bin/python3"
  nohup "$DETACH_PY" "$DIR/tools/detach.py" bash "$DIR/tools/ha-test-watchdog.sh" \
    "$STARTFILE" "$DIR/.ha-test-docker/watchdog.log" "$NAME" "$MAX_SECONDS" "$BRIDGE_PIDFILE" \
    >/dev/null 2>&1 &
  echo $! > "$WD_PIDFILE"
  disown
}

cmd_start() {
  if ! have_docker; then
    echo "❌ Docker-Daemon läuft nicht. Bitte in Docker Desktop oben rechts → starten (ggf. Lizenz akzeptieren)."
    open -a Docker 2>/dev/null
    return 1
  fi
  start_bridge
  SYNC_OK=1
  sync_integration || SYNC_OK=0
  if is_running; then
    setup_watchdog
    if [ "$SYNC_OK" -eq 1 ]; then
      echo "✅ Container $NAME läuft, neueste Integration ist geladen (Auto-Stop nach $((MAX_SECONDS / 60)) Min.)."
    else
      echo "⚠️  Container $NAME läuft — der Neulade-Versuch war unvollständig (alter Code aktiv, Auto-Stop nach $((MAX_SECONDS / 60)) Min.)."
    fi
    return 0
  fi
  echo "Starte Container $NAME (Port $PORT, Auto-Stop nach $((MAX_SECONDS / 60)) Min.) …"
  ( cd "$DIR/docker" && "$DOCKER" compose -f ha-test-server.yml up -d ) || return 1
  setup_watchdog
  echo "✅ Container gestartet (sichtbar in Docker Desktop). Watchdog: $(cat "$WD_PIDFILE")"
  echo ""
  echo "▶  Instanz ist fertig eingerichtet (Onboarding + MCP-Token + neueste Integration)."
  echo "   - BLE:       Powerbank in Reichweite + ein (Brücke: Port $BRIDGE_PORT, host.docker.internal)"
  echo "   - MCP-Tools: ~/.config/opencode/opencode.json → mcp.servers.\"ha-test\""
  echo "   - Token:     ~/.config/pixcharge-deploy/env  (HA_TEST_TOKEN)"
  echo "   - Neu erzeugen:  \"<RadiaCodePlus-venv>/bin/python\" tools/ha-test-token.py"
  echo "   - Tools fehlen im Chat? → opencode service restart"
  echo "   - UI:        http://127.0.0.1:$PORT  (User: test)"
}

cmd_stop() {
  stopped=0
  stop_bridge && stopped=1
  if [ -f "$WD_PIDFILE" ]; then
    WD="$(cat "$WD_PIDFILE" 2>/dev/null)"
    kill -0 "$WD" 2>/dev/null && { kill "$WD" 2>/dev/null; echo "Watchdog gestoppt."; stopped=1; }
    rm -f "$WD_PIDFILE"
  fi
  if have_docker; then
    if is_running; then
      "$DOCKER" stop "$NAME" && echo "Container $NAME gestoppt." && stopped=1
    else
      echo "Container lief nicht."
    fi
  else
    echo "Docker-Daemon läuft nicht – Container war nicht aktiv."
  fi
  rm -f "$STARTFILE"
}

cmd_status() {
  if bridge_running; then
    if BODY=$(curl -s -m 3 "http://127.0.0.1:${BRIDGE_PORT}/health") && \
       printf '%s' "$BODY" | grep -q '"connected": true'; then
      echo "✅ BLE-Brücke läuft (Port $BRIDGE_PORT) — Gerät verbunden, Powerbank bereit"
    elif printf '%s' "$BODY" 2>/dev/null | grep -q '"ok": false'; then
      echo "⚠️  BLE-Brücke läuft (Port $BRIDGE_PORT), Gerät noch nicht verbunden (Powerbank an + in Reichweite des Macs?)"
    else
      echo "⚠️  BLE-Brücke antwortet nicht (Log: .ha-test-docker/bridge.log)"
    fi
  else
    echo "BLE-Brücke läuft nicht."
  fi
  if is_running; then
    echo "✅ HA-Test-Server (Docker) läuft auf http://127.0.0.1:$PORT"
    if [ -f "$STARTFILE" ]; then
      ELAPSED=$(( $(date +%s) - $(cat "$STARTFILE") ))
      REMAIN=$(( MAX_SECONDS - ELAPSED ))
      [ "$REMAIN" -lt 0 ] && REMAIN=0
      echo "Verbleibend bis Auto-Stop: $((REMAIN / 60)) Min $((REMAIN % 60)) Sek"
    fi
  else
    echo "HA-Test-Server (Docker) läuft nicht."
    port_in_use && echo "(Port $PORT ist von einem anderen Prozess belegt.)"
  fi
}

case "${1:-}" in
  start) cmd_start ;;
  stop) cmd_stop ;;
  status) cmd_status ;;
  sync) sync_integration ;;
  *) echo "Nutzung: $0 {start|stop|status|sync}"; exit 1 ;;
esac
