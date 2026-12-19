#!/usr/bin/env bash
# Startet die lokale Home-Assistant-Instanz mit der PixCharge-Integration.
# Home Assistant ist im RadiaCodePlus-venv installiert.

PROJECT_DIR="$(dirname "$0")/.."
cd "$PROJECT_DIR"

PYTHON="/Users/saschabenker1/KI-Projekte/HA - RadiaCodePlus/.venv/bin/python"

if [ ! -x "$PYTHON" ]; then
  echo "Home-Assistant-venv nicht gefunden. Bitte PYTHON-Pfad anpassen."
  exit 1
fi

echo "Starte Home Assistant: http://127.0.0.1:8123"
exec "$PYTHON" -m homeassistant -c .ha-live
