# Home Assistant Integration: ORICO PixCharge Power Bank (PC-15-1C)

Steuerung des **PixCharge PC-15-1C** (16×16 RGB-Pixelmatrix, 5000 mAh Powerbank)
direkt aus Home Assistant über Bluetooth LE — ohne Hersteller-App.

## Funktionen

- **Pixel-Malprogramm** – Lovelace-Card wie ein kleines Malprogramm: jedes Pixel per Maus malen (klicken und ziehen), Farbpalette + eigener Farbwähler, Pipette, Farbeimer, Radierer, Rückgängig/Wiederholen
- **Gemälde verwalten** – aktuellen Zustand als Gemälde speichern, über ein Dropdown wieder öffnen (ins Malprogramm laden), auf die Matrix zeigen und löschen
- **Einzelne Pixel einfärben** – über die Card oder per Automation/Aktion
- **Gesamt-Helligkeit** – Schieberegler (1–100) an der Light-Entity und in der Card
- **Bild-Upload** – PNG/JPG/WebP werden auf 16×16 skaliert und auf der Matrix angezeigt
- **Dropdown gespeicherter Bilder** – alle hochgeladenen Bilder liegen in einer `select`-Entity und können per Dropdown (oder Automation) ausgewählt werden
- **Profile / System-Balken** – `select.profil` zeigt Profile wie `System`, `CPU` und `RAM`; CPU- und Speicherauslastung werden als Balken auf der Matrix gezeichnet
- **Messwert-Anzeigen** – Pegel-Balken, Histogramm und Zahlen (3×5-Schrift) direkt auf der Matrix, z. B. die Dosisrate eines RadiaCode
- An/Aus, Kopfstand-Modus

## Neu in 0.8

- **Malprogramm in der Card**: Ziehen malt, Rechtsklick radiert, 36-Farben-Palette plus eigener Farbwähler und zuletzt benutzte Farben; Werkzeuge Pinsel, Radierer, Füllen (Farbeimer), Pipette; Rückgängig/Wiederholen (auch `Strg`+`Z` / `Strg`+`Umschalt`+`Z`)
- **Ganze Matrix in einem Schritt senden**: neue Aktion `pixcharge.set_matrix` (Button „Auf Matrix anzeigen“) – deutlich schneller als 256 Einzelbefehle
- **Gemälde**: `pixcharge.save_painting`, `show_painting`, `delete_painting` und `get_painting`; neues Dropdown `select.gemalde`, Attribut `paintings` an der Light-Entity, Ordner `pixcharge_paintings` im HA-Konfigurationsverzeichnis
- **Bilder löschen**: `pixcharge.delete_image` (Button in der Card)
- **Card war nicht registriert**: der Code hatte kein `customElements.define` und
  kein `super()` im Konstruktor – dadurch konnte Lovelace die Card gar nicht
  erst erzeugen. Beides ist jetzt ergänzt.
- `services.yaml` war ungültiges YAML (beschriebene Felder mit „Optional:“) – korrigiert, die Feldbeschreibungen erscheinen jetzt in der HA-Oberfläche
- `show_image` funktionierte nicht (doppelt definierte `ImageStore.load`-Methode) – behoben

## Voraussetzungen

- Home Assistant **2024.1+** mit **Bluetooth-Integration** (der Bluetooth-Adapter muss *direkt* an HA angebunden sein; ESP32-**Bluetooth-Proxies funktionieren nicht**, da die Integration eine echte BLE-Verbindung aufbaut)
- Das PixCharge eingeschaltet und **nicht** mit der Handy-App verbunden (das Gerät lässt sich nur einmal verbinden)
- `bleak` und `Pillow` werden von Home Assistant automatisch installiert

## Installation

### Variante A: manuell

1. Ordner `custom_components/pixcharge` in das Home-Assistant-`custom_components`-Verzeichnis kopieren.
2. Home Assistant neu starten.
3. **Einstellungen → Geräte & Dienste → Integration hinzufügen → „PixCharge Power Bank (PC-15-1C)“**.
   - Das Gerät wird automatisch erkannt (advertet als `LED_BLE_…` o. ä.).
   - Falls nicht gefunden: MAC-Adresse manuell eintragen (z. B. mit dem CLI-Tool unten herausfinden).

### Variante B: HACS

`hacs.json` ist enthalten; das Repo kann in HACS als benutzerdefiniertes Integration-Repository hinzugefügt werden.

### Remote-Instanz aktualisieren (HAOS/SSH)

Der MCP-Endpunkt von Home Assistant kann keine Dateien schreiben. Für die aktuelle Remote-Instanz die Integration per SSH kopieren:

```bash
./tools/deploy_pixcharge.sh 192.168.2.180 root pixcharge:2HQQ
```

Optional, wenn der Config-Entry automatisch neu geladen werden soll:

```bash
HA_TOKEN='...token...' ./tools/deploy_pixcharge.sh 192.168.2.180 root pixcharge:2HQQ
```

Danach sollten `select.profil` und die Aktion `pixcharge.show_profile` vorhanden sein.

### Lovelace-Card (Malprogramm, Gemälde, Slider, Upload, Dropdowns)

1. Lovelace → **Einstellungen → Karten → „Custom card (raw JavaScript)“** (bei Card-Tools: „Custom card (raw js)“).
2. Inhalt von `lovelace/pixcharge-grid-card.js` einfügen, speichern.
3. Card hinzufügen:

```yaml
type: custom:pixcharge-grid-card
entity: light.display
title: PixCharge PC-15-1C
# optional: eigenes Profil-Dropdown und die Sensoren für die Live-Anzeige
profiles_entity: select.profil
cell_size: 20        # Kantenlänge eines Pixels in px (8–40, Standard 20)
live: false          # true = jeder gemalte Pixel sofort auf die Matrix senden
energy:
  PV: sensor.evcc_pv_power
  Netz: sensor.evcc_grid_power
  Haus: sensor.evcc_home_power
  Batt: sensor.evcc_battery_soc
```

> Hinweis: Die Light-Entity heißt bei automatischer Benennung `light.<gerätename>_display`; den exakten Namen findet man unter Entwickler-Tools → Entities.

> **Visueller Editor**: Beide Cards (Grid und Paint) unterstützen den Lovelace-
> visuellen Card-Editor — in der Card-Editor-Ansicht (statt YAML) erscheinen
> die Felder **Entity**, **Titel**, **Pixelgröße**, **sofort senden** und bei der
> Grid-Card **Profil-Dropdown**. Die Cards liefern dafür statische Methoden
> `getConfigForm()` (Schema), `getStubConfig()` (Default-Entity beim Anlegen)
> und `getDefaultConfig()`. Unbekannte YAML-Felder (z. B. `energy`) bleiben
> unverändert erhalten.

**Bedienung des Malprogramms**

- **Palette**: 36 Farbfelder, dazu ein eigener Farbwähler (`<input type="color">`) und die zuletzt benutzten Farben.
- **Pinsel**: klicken oder mit gedrückter Maustaste über das Raster ziehen. **Rechtsklick** radiert während des Malens.
- **Radierer / Füllen / Pipette**: Füllen färbt die zusammenhängende Fläche, Pipette übernimmt die Farbe eines Pixels in die Palette.
- **Rückgängig / Wiederholen**: Buttons oder `Strg`+`Z` bzw. `Strg`+`Umschalt`+`Z`.
- **„Auf Matrix anzeigen“**: sendet den ganzen Zustand mit einem Befehlsschritt (`set_matrix`). Ohne diesen Button (und ohne `live: true`) bleibt die Malerei nur im Browser – die Matrix ändert sich nicht.
- **„Matrix laden“**: holt den aktuellen Stand der Matrix zurück in den Editor.
- **Gemälde**: Name eintippen (oder das Dropdown verwenden) → **Speichern**. Das Dropdown listet alle Gemälde; **Öffnen** lädt eines in den Editor (ohne das Gerät zu verändern), **Anzeigen** malt es auf die Matrix, **Löschen** entfernt es nach Rückfrage.
- **Bilder**: wie bisher PNG/JPG hochladen, auswählen und neu auch löschen.

**Gemälde-Modus (eigener Tab in der Card)**

Die Card hat zwei Modi, umschaltbar über die Tabs **Malen** / **Gemälde** oben rechts:

- **Malen**: das Malprogramm (Editor, Palette, Werkzeuge, Matrix, Bilder, Profile, Energie).
- **Gemälde**: reine Gemälde-Ansicht — Dropdown aller Gemälde, Raster-Vorschau des gewählten Gemäldes, **Speichern** (aktueller Editor-Zustand wird als Gemälde gespeichert), **Anzeigen** (auf der Matrix), **Öffnen** (lädt das Gemälde in den Malprogramm-Editor und wechselt den Modus) und **Löschen** (nach Rückfrage). Der Malprogramm-Editor ist im Gemälde-Modus ausgeblendet.

Die Vorschau lädt die Pixel über die Antwort-Aktion `pixcharge.get_painting` — das Gerät wird dabei nicht angefasst (kein Seiteneffekt).

### Paint-Card (freihändiges Malen wie in MS Paint)

Für freihändiges Zeichnen gibt es eine zweite Card, `lovelace/pixcharge-paint-card.js`
(`type: custom:pixcharge-paint-card`) — sie zeichnet auf einem Canvas (16×16 Pixel,
gepixelt skaliert), nicht auf Klick-Raster:

1. Lovelace → **Einstellungen → Karten → „Custom card (raw JavaScript)“**, Inhalt von
   `lovelace/pixcharge-paint-card.js` einfügen, speichern.
2. Card hinzufügen:

```yaml
type: custom:pixcharge-paint-card
entity: light.display
title: PixCharge Paint
# optional:
live: false     # true = jeder Strich wird am Ende sofort gesendet
cell_size: 20   # Kantenlänge eines Pixels in px (Standard 20, 8–40)
```

**Bedienung**

- **Pinsel** (●/◐/◉ = 1/3/5 Pixel), **Radierer** (Rechtsklick radiert ebenfalls), **Füllen**, **Pipette**
- **Rückgängig/Wiederholen** (Buttons oder `Strg`+`Z` / `Strg`+`Umschalt`+`Z`)
- **Auf Matrix anzeigen**: sendet den ganzen Canvas-Zustand mit einem Schritt (`set_matrix`)
- **Matrix laden**: holt den aktuellen Gerätstand zurück in den Editor
- **Entwürfe** (Tab **Gemälde**): Speichern (aktueller Editor-Zustand), Anzeigen (auf der Matrix),
  Öffnen (lädt in den Editor und wechselt zurück), Löschen (nach Rückfrage) — mit Raster-Vorschau
  des gewählten Entwurfs. Die Vorschau lädt Pixel über `pixcharge.get_painting` (kein Seiteneffekt).

## Auto-Reconnect / Wiederverbindung

Wenn das Powerbank offline oder gerade nicht sichtbar ist, versucht die Integration
automatisch, es wieder zu verbinden:

- alle `reconnect_interval` Sekunden (Standard: 30),
- zusätzlich sofort, wenn Home Assistant eine Werbung mit der PixCharge-Service-UUID
  `000000fa-0000-1000-8000-00805f9b34fb` sieht,
- Reconnect verbindet über die Home-Assistant-Bluetooth-Discovery und
  `bleak_retry_connector.establish_connection`,
- nach erfolgreichem Reconnect wird das Gerät eingeschaltet und die Entities
  (`light.display`, `select.bild`, `select.profil`) aktualisiert.

In der Einrichtung gibt es das Feld **„Auto-Reconnect alle N Sekunden“**.

Wichtig für Home Assistant / macOS: Home Assistant nutzt die `habluetooth`-Bluetooth-Integration.
CoreBluetooth kann auf macOS bei BLE-Geräten wechselnde Adressen/UUID-artige Identitäten
anzeigen. Eine einmal gespeichete MAC kann dadurch veraltet sein. Die Integration
deshalb nicht primär auf eine feste MAC vertrauen, sondern das Gerät über Service-UUID
und Namen (`LED_BLE_…`, `PixCharge`, `PC-15` usw.) suchen.

## Entities

| Entity | Funktion |
|---|---|
| `light.display` | An/Aus, Helligkeit (Schieberegler), RGB = Matrix einfärben |
| `select.bild` | Dropdown aller gespeicherten Bilder; Auswahl zeigt das Bild |
| `select.gemalde` | Dropdown aller gespeicherten Gemälde; Auswahl zeigt das Gemälde |
| `select.profil` | Dropdown der Profile; Auswahl zeigt z. B. CPU- und RAM-Balken |

Attribute der Light-Entity (für die Card und Diagnose): `matrix` (256 Farben als Hex-Liste), `width`, `height`, `device_brightness` (1–100), `images`, `paintings`, `profiles`.

Gespeichert wird im HA-Konfigurationsverzeichnis: `pixcharge_images/` (hochgeladene Bilder) und `pixcharge_paintings/` (Gemälde aus dem Malprogramm, je ein PNG in Matrixgröße).

## Aktionen (Services)

```yaml
# Einzelnes Pixel
- service: pixcharge.set_pixel
  data:
    entity_id: light.pixcharge_display
    x: 8
    y: 8
    color: "#ff8800"

# Alles einfärben / löschen
- service: pixcharge.fill
  data: { entity_id: light.pixcharge_display, color: "#00ff00" }
- service: pixcharge.clear
  data: { entity_id: light.pixcharge_display }

# Helligkeit 1-100
- service: pixcharge.set_brightness
  data: { entity_id: light.pixcharge_display, brightness: 60 }

# Bild aus Dateipfad anzeigen (Pfad im HA-Konfigurationsverzeichnis)
- service: pixcharge.upload_image
  data:
    entity_id: light.pixcharge_display
    path: pixcharge_images/sonnenblume.png
    name: sonnenblume.png

# Gespeichertes Bild zeigen
- service: pixcharge.show_image
  data: { entity_id: light.pixcharge_display, name: sonnenblume.png }

# Bild wieder löschen
- service: pixcharge.delete_image
  data: { entity_id: light.pixcharge_display, name: sonnenblume.png }

# Ganze Matrix in einem Schritt setzen (256 Farben, zeilenweise von links oben)
- service: pixcharge.set_matrix
  data:
    entity_id: light.pixcharge_display
    colors: ["#ff0000", "#00ff00", "..."]   # genau width*height Einträge

# Aktuellen Zustand als Gemälde speichern (Name ohne .png)
- service: pixcharge.save_painting
  data:
    entity_id: light.pixcharge_display
    name: sonne

# Gemälde zeigen / aus dem Editor speichern (Pixel wie bei set_matrix)
- service: pixcharge.show_painting
  data: { entity_id: light.pixcharge_display, name: sonne.png }
- service: pixcharge.delete_painting
  data: { entity_id: light.pixcharge_display, name: sonne.png }

# Pixel eines Gemäldes abfragen (Antwort-Aktion, Gerät bleibt unverändert)
- service: pixcharge.get_painting
  data: { entity_id: light.pixcharge_display, name: sonne.png }
  response_variable: gemalde
# danach z. B. gemalde.colors in einer Automation verwenden

# Profil anzeigen, z. B. CPU/RAM des Home-Assistant-Hosts
- service: pixcharge.show_profile
  data:
    entity_id: light.pixcharge_display
    profile: System

# Live-Energieprofil
- service: pixcharge.show_profile
  data:
    entity_id: light.pixcharge_display
    profile: Energie

# Display ausschalten (Profil ohne Anzeige)
- service: pixcharge.show_profile
  data:
    entity_id: light.pixcharge_display
    profile: Keines

# Profil-Anzeige automatisch alle 60 Sekunden aktualisieren (0 = aus)
- service: pixcharge.set_profile_interval
  data:
    entity_id: light.pixcharge_display
    interval: 60

# Profil aus einzelnen Prozentwerten bauen
- service: pixcharge.show_profile
  data:
    entity_id: light.pixcharge_display
    values: [72, 81]
    labels: [CPU, RAM]
    colors: [#ffcc00, #00c8ff]
```

Beispiel-Automation (Akku-Status als Farbumschalung):

```yaml
automation:
  - alias: "PixCharge: Akkustand"
    trigger:
      - platform: time_pattern
        minutes: "/5"
    action:
      - service: pixcharge.fill
        data:
          entity_id: light.pixcharge_display
          color: >
            {% set s = states('sensor.batterie') | float %}
            {{ "#00ff00" if s > 80 else "#ffcc00" if s > 40 else "#ff0000" }}
```

Gespeicherte Bilder liegen unter `<HA-Konfigurationsverzeichnis>/pixcharge_images/`.

## CLI-Testtool (ohne Home Assistant)

Zum Prüfen, ob das Protokoll funktioniert, und zum Herausfinden der MAC-Adresse:

```bash
pip install bleak pillow
python tools/pixcharge_cli.py scan
python tools/pixcharge_cli.py brightness AA:BB:CC:DD:EE:FF 75
python tools/pixcharge_cli.py pixel AA:BB:CC:DD:EE:FF 0 0 "#ff0000"
python tools/pixcharge_cli.py image AA:BB:CC:DD:EE:FF test.png
```

## Test-Instanz (Docker-Container — die einzige Testplattform)

```bash
./tools/ha-test-server-docker.sh start    # Container + BLE-Brücke, Auto-Stop nach 30 Min.
./tools/ha-test-server-docker.sh status   # Zustand: Container, Brücke, Restzeit
./tools/ha-test-server-docker.sh stop     # Container + Brücke beenden
./tools/ha-test-server-docker.sh sync     # aktuellen Quellstand in den Container spiegeln
```

- **Immer neuester Stand:** Bei jedem `start` (und bei `sync`) wird
  `custom_components/pixcharge/` nach `.ha-test-docker/custom_components/` gespiegelt;
  läuft der Container, wird er neu gestartet, damit Home Assistant den Code lädt.
- **UI:** `http://127.0.0.1:8124` (User `test`)
- **MCP:** `http://127.0.0.1:8124/api/mcp` — als Server `ha-test` in
  `~/.config/opencode/opencode.json` registriert. Token `HA_TEST_TOKEN` in
  `~/.config/pixcharge-deploy/env`; neu erzeugen mit `tools/ha-test-token.py`.
  Fehlen im Chat Tools: `opencode service restart`.
  Direkt aus der Shell: `tools/mcp-call.py <tool> [args_json]`
  (z. B. `tools/mcp-call.py homeassistant__GetLiveContext`).
- **Bluetooth:** Docker auf macOS (Linux-VM) hat keinen Zugriff auf den
  Bluetooth-Adapter. Die BLE-Brücke `tools/pixcharge_bridge.py` läuft deshalb
  nativ auf dem Mac (Projekt-venv `.venv-bridge`, Port 8090) und hält die
  GATT-Verbindung zur Powerbank; der Container spricht sie über
  `host.docker.internal:8090` an (`bridge_url` in der pixcharge-Entry).
  Powerbank muss **an** und in Reichweite des Macs sein — während des Ladens
  (USB) wird meist nicht beworben.

Zur Entwicklung ohne Docker (nur in-process, ohne Container):
`tests/test_ha_integration.py` (simuliertes BLE-Gerät, benötigt die
RadiaCodePlus-venv) und `tools/ha_live_test.py`.

Hinweis: Auf macOS ändert CoreBluetooth die Geräteadresse bei jedem Scan –
die Integration sucht das Gerät daher automatisch anhand des Namens (`IDM-…`)
neu, bevor sie verbindet.

Testbilder und Pegel- demos gibt es mit `tools/make_test_image.py` (16×16,
Achsen zum Prüfen des Mappings):

```bash
python tools/make_test_image.py                 # ASCII-Vorschau + PNGs erzeugen
python tools/make_test_image.py --send          # Testbild aufs Powerbank
python tools/make_test_image.py --gauge 0.35 --send   # Dosisanzeige (Zahl + Balken)
python tools/make_test_image.py --number "12.5" --send
```

## Remote-Betrieb über eine BLE-Brücke (Proxy)

Home Assistant muss **nicht** in Bluetooth-Reichweite des Powerbanks sein. Eine
kleine Brücke (`tools/pixcharge_bridge.py`) läuft auf einem Gerät in der Nähe des
PixCharge (Raspberry Pi, zweiter Rechner, Mac) und übersetzt HTTP → BLE:

```bash
pip install aiohttp bleak pillow
python tools/pixcharge_bridge.py --address auto --port 8090
```

Endpunkte:

| Endpoint | Bedeutung |
| --- | --- |
| `GET /health` | `{ok: true, connected: true, address: "…"}` |
| `POST /send` | `{"payload": [5, 0, 4, 128, 50]}` → Helligkeit 50 |
| `GET /scan` | Liste der in Reichweite gefundenen BLE-Geräte |

In der Integration bei der Einrichtung einfach das Feld **„Remote-URL (BLE-Brücke)“**
ausfüllen, z. B. `http://raspi.local:8090`. Die Integration prüft dann `/health`
und sendet alle Protokollbytes über die Brücke – die BLE-Verbindung zum Powerbank
verwaltet die Brücke selbst (inkl. Auto-Reconnect).

**Warum kein „Bluetooth-Proxy“?** Ein ESP32 oder ähnlicher Bluetooth-Proxy kann
nur Advertisements weiterreichen, aber keine echte GATT-Verbindung durchleiten.
Diese Geräte brauchen eine vollständige GATT-Verbindung (Schreiben auf `fa02`,
ACKs auf `fa03`) – deshalb ist HTTP→BLE der funktionierende Weg.

## Messwerte anzeigen: Dosis-Pegel, Histogramm, Zahlen

Seit 0.2.0/0.3.0 kann die Matrix als Anzeige für Sensorwerte genutzt werden
(Farbe automatisch grün/gelb/rot nach Schwellwerten):

```yaml
# Dosisanzeige: Zahl oben (0.35), darunter ein Balken, der von links
# nach rechts wächst. 16 Spalten entsprechen 0.1 … 100 µSv/h (logarithmisch)
- service: pixcharge.show_gauge
  data:
    entity_id: light.pixcharge_display
    value: 0.35
    maximum: 100
    minimum: 0.1
    scale: log
    thresholds: [1, 10]

# Nur ein Balken, ohne Zahl
- service: pixcharge.show_level
  data:
    entity_id: light.pixcharge_display
    value: 12
    maximum: 100
    scale: log
    thresholds: [1, 10]

# Nur eine Zahl oder ein kurzer Text (3x5-Schrift, max. 5 Zeichen)
- service: pixcharge.show_number
  data:
    entity_id: light.pixcharge_display
    value: 12.5
    color: "#ff8800"

# Spektrum (16 Bins) als Histogramm
- service: pixcharge.show_histogram
  data:
    entity_id: light.pixcharge_display
    values: [3, 7, 12, 40, 18, 6, 4, 2, 1, 0, 0, 0, 0, 0, 0, 0]

# Anzeige auffrischen, wenn einzelne Pixel verloren gingen
- service: pixcharge.refresh
  data:
    entity_id: light.pixcharge_display
```

So sieht `show_gauge` mit 0.35 µSv/h auf der 16×16-Matrix aus:

```
.GGG...GGG.GGG..        ← Zahl "0.35"
.G.G.....G.G....
.G.G...GGG.GGG..
.G.G.....G...G..
.GGG..GGGG.GGG..
................
GGW.............        ← Balken (3 von 16 Spalten), weisse Kante
GGW.............
...
GGWo...o...o...o        ← dunkle Striche = 25 / 50 / 75 %
```

Fertige Automationen für einen RadiaCode-103 (Integration *RadiacodePlus*)
liegen in `examples/radiacode_pixcharge.yaml`.

Mit `tools/make_test_image.py` lässt sich alles ohne Home Assistant prüfen:

```bash
python tools/make_test_image.py --gauge 0.35 --send
python tools/make_test_image.py --number "12.5" --send
python tools/make_test_image.py --send          # Testbild zur Achsen-Prüfung
```

## Profile: CPU und RAM als Balken

Die Integration hat einen Profil-Dropdown `select.profil`. Standardprofile sind:

| Profil | Balken |
|---|---|
| `System` | CPU und RAM des Home-Assistant-Hosts |
| `CPU` | nur CPU-Last |
| `RAM` | nur Speicherauslastung |
| `Energie` | Live-Energie aus PV, Netz, Hausverbrauch und Hausbatterie |
| `Keines` | keine Anzeige – das Display wird ausgeschaltet |

Das Profil `Energie` nutzt standardmäßig diese HA-Sensoren:

| Balken | Standard-Entity | Bedeutung |
|---|---|---|
| PV | `sensor.evcc_pv_power` | aktuelle PV-Leistung |
| Netz | `sensor.evcc_grid_power` | Netzbezug/-einspeisung; negative Werte werden als Balkenlänge verwendet |
| Haus | `sensor.evcc_home_power` | aktueller Hausverbrauch |
| Batt | `sensor.evcc_battery_soc` | Ladezustand der Hausbatterie |

Falls deine Sensor-IDs anders heißen, einfach im JSON-Feld anpassen. Die `maximum`-Werte sind Skalenreferenzen: bei PV/Netz 10000 W, bei Haus 1000 W.

**Darstellung:** Profile mit drei oder mehr Balken werden senkrecht gezeichnet – pro Balken eine Spalte, darunter ein einzelner Buchstabe (`P`, `N`, `H`, `B`). Die Oberseite jedes Balkens ist weiß, damit die Füllhöhe auf der 16x16-Matrix gut zu erkennen ist. Profile mit zwei Balken nutzen das ältere Layout mit Text-Label und horizontalem Balken.

Die CPU-/RAM-Werte werden mit `psutil` gelesen, wenn verfügbar. Wenn `psutil` nicht installiert ist, nutzt die Integration auf Linux den Fallback über `/proc/stat` und `/proc/meminfo`.

Eigene Profile können in der Einrichtung als JSON eingetragen werden. Für eine bereits eingerichtete Instanz gibt es bei **Einstellungen → Geräte & Dienste → PixCharge → Optionen** dasselbe JSON-Feld; dort lässt sich auch der Auto-Reconnect ändern.

```json
[
  {
    "name": "System",
    "bars": [
      {"label": "CPU", "metric": "cpu", "maximum": 100, "color": "#ffcc00"},
      {"label": "RAM", "metric": "memory", "maximum": 100, "color": "#00c8ff"}
    ]
  },
  {
    "name": "Energie",
    "bars": [
      {"label": "PV", "entity": "sensor.evcc_pv_power", "maximum": 10000, "color": "#ffd100"},
      {"label": "Netz", "entity": "sensor.evcc_grid_power", "absolute": true, "maximum": 10000, "color": "#ff6666"},
      {"label": "Haus", "entity": "sensor.evcc_home_power", "maximum": 1000, "color": "#66c2ff"},
      {"label": "Batt", "entity": "sensor.evcc_battery_soc", "maximum": 100, "color": "#00ff99"}
    ]
  },
  {
    "name": "HA-Sensor",
    "bars": [
      {
        "label": "DS1522 CPU",
        "entity": "sensor.ds1522plus_cpu_utilization_total",
        "maximum": 100,
        "color": "#ff0000"
      }
    ]
  }
]
```

`metric` unterstützt `cpu` und `memory`/`ram`. Alternativ kann ein Balken aus einer bestehenden Home-Assistant-Sensor-Entity mit `entity` gespeist werden. Der Balken wird auf der 16×16-Matrix gezeichnet: Label (3×5-Schrift), Balken von links nach rechts, weiße Spitze und dunkle Skalenpunkte bei 25/50/75 %.

Die Lovelace-Card zeigt dieselben Profile in einem zweiten Dropdown. In einer Automation kann ein Profil zum Beispiel alle Minute aktualisiert werden:

```yaml
automation:
  - alias: "PixCharge: Energieprofil live aktualisieren"
    trigger:
      - platform: time_pattern
        minutes: "/1"
    action:
      - service: pixcharge.show_profile
        data:
          entity_id: light.pixcharge_display
          profile: Energie
```

## Intervall für die Profil-Anzeige

Die Integration kann das aktuell ausgewählte Profil **selbstständig in einem
Intervall neu zeichnen** – ohne Automation:

- Bei der Einrichtung gibt es das Feld **„Profil-Anzeige alle N Sekunden
  aktualisieren“** (Standard: 60, `0` = aus, erlaubt: 10–3600).
- Unter **Einstellungen → Geräte & Dienste → PixCharge → Optionen** lässt es
  sich später ändern.
- Direkt per Aktion:

```yaml
- service: pixcharge.set_profile_interval
  data:
    entity_id: light.display
    interval: 60
```

`interval: 0` schaltet die Automatik ab.

In der Lovelace-Card gibt es dafür ein eigenes Dropdown („Auto: aus“,
„alle 30 s“ … „alle 1 h“); die eingestellte Zeit erscheint in der
Live-Zeile unter dem Grid.

Effizient: es werden nur Pixel gesendet, die sich geändert haben. Bleiben PV,
Netz und Batterie unverändert, gehen beim Intervall **null Pakete** raus. Der
Task verbindet sich bei Bedarf automatisch neu, bevor er zeichnet.

Besonderer Fall **`Keines`**: Mit diesem Profil hält das Intervall das Display
dauerhaft **aus** – schaltet jemand das Display manuell an, macht der nächste
Refresh es wieder aus. Umgekehrt wird ein ausgeschaltetes Display beim Zeichnen
eines echten Profils automatisch wieder eingeschaltet.

Der aktuelle Zustand steht in den Attributen der Light-Entity:
`profile_interval` und `current_profile`.

## Koordinaten-Mapping (wichtig für Bilder und Pixel)

Live-Test am PC-15-1C (Hasen-Muster und Hälfentest, 18.11.2026): das Panel
legt einen gesendeten Geräte-Pixel `(X, Y)` direkt als

```
Spalte = X        Zeile = Y
```

ab – **ohne Drehung oder Spiegelung**. Die Integration nutzt deshalb standardmäßig
`Mapping: none`; `pixcharge.set_pixel` mit `x: 0, y: 0` setzt **oben-links**,
`x: 15, y: 15` **unten-rechts**, und hochgeladene Bilder erscheinen seitenrichtig.

Falls ein anderes Panel (andere Charge-Reihe) die Koordinaten vertauscht,
bei der Einrichtung **„Mapping: rot90“** wählen.

Prüfen lässt sich das mit einem eindeutigen Muster:

```bash
python tools/test_orientation.py        # Standard-Mapping (none)
python tools/test_orientation.py --raw  # Fallback rot90, zum Vergleich
```

Erwartung beim letzten Muster: obere Hälfte grün, untere Hälfte gelb, linke Spalte blau.

Das PC-15-1C nutzt die **iDotMatrix**-Protokollfamilie (offizielle App: „iDot Matrix“).
Diese Geräte advertisieren als `IDM-XXXXXX` mit:

- Service-UUID `000000fa-0000-1000-8000-00805f9b34fb`
- Schreiben: `0000fa02-…` (write without response), Antworten/ACKs: `0000fa03-…`
- Befehle: `[LEN_LO LEN_HI CMD_LO CMD_HI DATEN…]` (little-endian)
  - `0x0107` An/Aus, `0x8004` Helligkeit (5–100),
  - `0x0105` Einzel-Pixel: **`[0, R, G, B, X, Y]`** (führende `0` ist Pflicht!),
  - `0x0104` DIY-Modus (`1` = an), `0x0202` Vollfläche,
  - `0x8006` Kopfstand, `0x8001` Uhrzeit `[JJ MM TT WD HH MM SS]`, `0x8003` Standard-Modus

Bilder werden Pixel für Pixel übertragen (256 Befehle ≈ 1–2 s), was robuster
ist als die PNG-Chunk-Übertragung der Hersteller-App. GIF-Animationen sind
nicht enthalten (könnten später ergänzt werden).

**Wichtig für die Discovery:** Die Geräte senden ihre BLE-Advertisements nur,
wenn das Display aktiv ist. Wenn das PixCharge in der Handy-App verbunden ist,
broadcastet es nicht mehr – HA kann es dann nicht finden.

## Troubleshooting

| Problem | Lösung |
|---|---|
| Gerät nicht gefunden | Gerät einschalten, Handy-App schließen; ggf. MAC per `pixcharge_cli.py scan` ermitteln und manuell eintragen |
| „Gerät nicht erreichbar“ | Nur eine BLE-Verbindung möglich – App/andere Clients trennen; Reichweite prüfen |
| Pixel flackert / „Auto Update“ | Der DIY-Modus wird beim Einschalten automatisch gesetzt |
| Bluetooth-Proxy (ESP32) | wird von dieser Integration nicht unterstützt (direkte BLE-Verbindung nötig) |

## Projektstruktur

```
custom_components/pixcharge/      HA-Integration (Config-Flow, Light, Select, Services)
  ├── ble.py                      BLE-/Remote-Client + Matrix-Zustand
  ├── const.py                    UUIDs, Opcodes, Konfigurationskeys
  ├── config_flow.py              Einrichtung (Discovery, MAC/UUID, optionale Brücke)
  ├── light.py                    light.pixcharge_display  (An/Aus, Helligkeit, Füllfarbe)
  ├── profiles.py                 Profile, CPU/RAM-Fallback, Balkenwerte
  ├── select.py                   select.bild / select.gemalde / select.profil (Dropdowns)
  ├── services.yaml               eigene Aktionen (set_pixel, fill, set_matrix, save_painting, …)
lovelace/pixcharge-grid-card.js   Lovelace-Card: Pixel-Malprogramm, Gemälde-Modus, Slider, Upload, Dropdowns
lovelace/pixcharge-paint-card.js  Lovelace-Card: freihändiges Malprogramm (Paint), Entwürfe speichern/öffnen/löschen
tools/pixcharge_cli.py            CLI zum Testen des Protokolls
tools/deploy_pixcharge.sh         Kopiert custom_components/pixcharge auf eine HAOS-Instanz
tools/pixcharge_bridge.py         HTTP→BLE-Brücke für den Remote-Betrieb
tools/test_orientation.py         Live-Test von Mapping & Helligkeit (Muster mit Foto-Check)
tools/test_showcase.py          ausführlicher Live-Test (Muster, Helligkeit)
tools/test_pixels.py            kürzere Pixel-Sequenz zur Kontrolle
tools/ble_monitor.py            Scan-Monitor (wer advertisiert gerade?)
tests/test_protocol.py          prüft die Kommandobytes gegen die Referenz
tests/test_paintings.py         prüft Gemälde-Speicher, PNG-Rundweg und Matrix-Parsing
tests/test_ha_integration.py    kompletter Test in einer echten HA-Instanz (simuliertes Gerät)
```
