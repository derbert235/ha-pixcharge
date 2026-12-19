#!/usr/bin/env bash
# Kopiert die PixCharge-Integration auf eine Home-Assistant-Instanz (HAOS/Linux).
#
# Aufruf:
#   ./tools/deploy_pixcharge.sh 192.168.2.180 root
#
# Voraussetzung: SSH-Zugriff auf die HA-Instanz. Der HA-MCP-Token kann Dateien
# nicht schreiben; er kann nach dem Kopieren nur die Config-Entry neu laden.

set -euo pipefail

host="${1:-192.168.2.180}"
user="${2:-root}"
entry_id="${3:-}"
token="${HA_TOKEN:-}"

if [[ ! -d "custom_components/pixcharge" ]]; then
  echo "custom_components/pixcharge nicht gefunden. Bitte im Projektverzeichnis starten."
  exit 1
fi

echo "Kopiere PixCharge nach ${user}@${host}:/config/custom_components/pixcharge"
ssh "${user}@${host}" "mkdir -p /config/custom_components && rm -rf /config/custom_components/pixcharge"
scp -r "custom_components/pixcharge" "${user}@${host}:/config/custom_components/pixcharge"

echo "Home Assistant neu starten (falls das `ha`-Kommando verfügbar ist):"
ssh "${user}@${host}" "if command -v ha >/dev/null 2>&1; then ha core restart; else echo 'Bitte Home Assistant manuell neu starten.'; fi"

if [[ -n "$token" && -n "$entry_id" ]]; then
  echo "PixCharge-Config-Entry neu laden ..."
  curl -sS -X POST "http://${host}:8123/api/mcp" \
    -H "Content-Type: application/json" \
    -H "Accept: application/json" \
    -H "Authorization: Bearer ${token}" \
    -d "{\"jsonrpc\":\"2.0\",\"method\":\"tools/call\",\"params\":{\"name\":\"config__reload_config_entry\",\"arguments\":{\"entry_id\":\"${entry_id}\"}},\"id\":1}"
  echo
fi

echo "Danach im HA prüfen: Einstellungen -> Geräte & Dienste -> PixCharge -> neu laden."
