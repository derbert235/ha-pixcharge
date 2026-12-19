# PixCharge 0.8.0 auf die HA-Instanz (192.168.2.180) spielen

Stand: Die Instanz läuft mit PixCharge 0.7. Neu in **0.8** ist das
**Pixel-Malprogramm mit Gemälde-Speicher** in der Lovelace-Card:

- ganze Matrix in einem Schritt senden (`pixcharge.set_matrix`)
- Gemälde speichern / laden / löschen (`save_painting`, `get_painting`,
  `show_painting`, `delete_painting`) und das neue Dropdown `select.gemalde`
- Bilder löschen (`pixcharge.delete_image`)
- zwei behobene Fehler aus 0.7: `show_image` schlug fehl (doppelt definierte
  `ImageStore.load`-Methode) und `services.yaml` war ungültiges YAML
- die Lovelace-Card fehlte bisher komplett im Browser: es gab kein
  `customElements.define` und kein `super()` im Konstruktor – jetzt ergänzt,
  die Card lässt sich erstmals als „Custom card (raw JavaScript)“ verwenden

Fertiges Paket: `dist/pixcharge-0.8.0.zip`

---

## 1. Dateien kopieren (SSH)

Home Assistant kann über die API keine Dateien schreiben, deshalb muss der
Ordner auf die HA-Instanz kopiert werden.

```bash
cd "/Users/saschabenker1/KI-Projekte/HA - PixCharge Power Bank"

# alte Version entfernen
ssh root@192.168.2.180 "rm -rf /config/custom_components/pixcharge"

# neue Version kopieren
scp -r custom_components/pixcharge root@192.168.2.180:/config/custom_components/pixcharge
```

Wer das lieber mit einem Skript macht:

```bash
./tools/deploy_pixcharge.sh 192.168.2.180 root pixcharge:2HQQ
```

`sshpass` ist auf dem Mac nicht installiert. Falls du das Skript nicht
interaktiv benutzen möchtest, hilft ein einmaliger Alias:

```bash
brew install sshpass
sshpass -p 'DEIN_SSH_PASSWORD' ssh root@192.168.2.180 "rm -rf /config/custom_components/pixcharge"
sshpass -p 'DEIN_SSH_PASSWORD' scp -r custom_components/pixcharge root@192.168.2.180:/config/custom_components/pixcharge
```

### Kein SSH? Zwei Alternativen

1. **File-Manager-Add-on** (HAOS): wenn installiert, Ordner
   `custom_components/pixcharge` im Add-on öffnen, alten Ordner löschen,
   die Dateien aus dem ZIP hinein-kopieren.
2. **Samba-Share-Add-on**: `/config` als Netzwerkshare öffnen und
   `custom_components/pixcharge` dort ersetzen.

Beide Wege enden genauso: Home Assistant neu starten.

---

## 2. Home Assistant neu starten

Ein einfaches Reload der Config-Entry reicht nicht, weil sich der Code der
Integration ändert:

**Einstellungen → System → Home Assistant neu starten**

(oder auf der HA-Instanz: `ha core restart`)

Danach kann ich den Entry per MCP neu laden, wenn du möchtest.

---

## 3. Prüfen, dass die neue Version aktiv ist

Entwickler-Tools → Services: `pixcharge.show_profile` muss existieren.

Entwickler-Tools → Entities: `select.profil` muss diese Optionen haben:

```text
System, CPU, RAM, Energie, Keines
```

Test direkt in der YAML-Konsole:

```yaml
service: pixcharge.show_profile
data:
  entity_id: light.display
  profile: Energie
```

… und zum Ausschalten:

```yaml
service: pixcharge.show_profile
data:
  entity_id: light.display
  profile: Keines
```

Erwartung: die Matrix wird schwarz und `light.display` zeigt den Zustand
**off**. Das bleibt so, selbst wenn jemand das Display manuell wieder
einschaltet (das Intervall-Refresh drückt es bei „Keines“ wieder runter).
Wird danach ein echtes Profil (z. B. `Energie`) gewählt, knipst die
Integration das Display automatisch wieder an.

Erwartung auf der 16x16-Matrix: vier senkrechte Balken
(P = PV, N = Netz, H = Haus, B = Batterie), darüber die aktuelle
Füllhöhe, darunter ein Buchstabe pro Balken.

Live-Werte der verwendeten Sensoren (Stand beim Test):

| Balken | Entity | Wert |
|---|---|---|
| PV | `sensor.evcc_pv_power` | 1467 W |
| Netz | `sensor.evcc_grid_power` | 2399 W (negative Werte = Einspeisung, Balkenlänge bleibt positiv) |
| Haus | `sensor.evcc_home_power` | 283 W |
| Batt | `sensor.evcc_battery_soc` | 0 % |

---

## 3b. Malprogramm und Gemälde prüfen

Entwickler-Tools → Dienste: diese Aktionen müssen existieren:

```text
pixcharge.set_matrix, pixcharge.save_painting, pixcharge.get_painting,
pixcharge.show_painting, pixcharge.delete_painting, pixcharge.delete_image
```

Entwickler-Tools → Entitäten: es muss ein **`select.gemalde`** geben
(Optionsliste zunächst leer).

Test in der YAML-Konsole – aktuellen Zustand als Gemälde sichern:

```yaml
service: pixcharge.save_painting
data:
  entity_id: light.display
  name: test
```

Danach anzeigen und wieder aufräumen:

```yaml
service: pixcharge.show_painting
data:
  entity_id: light.display
  name: test.png
```

```yaml
service: pixcharge.delete_painting
data:
  entity_id: light.display
  name: test.png
```

Erwartung: im HA-Konfigurationsverzeichnis entsteht `pixcharge_paintings/test.png`
(PNG in Matrixgröße), das Gemälde erscheint im Dropdown `select.gemalde` und im
Attribut `paintings` von `light.display`; nach `delete_painting` ist beides weg.

Ganze Matrix in einem Schritt (256 Farben, zeilenweise von links oben):

```yaml
service: pixcharge.set_matrix
data:
  entity_id: light.display
  colors: ["#ff0000", "#00ff00", "#0000ff"]   # genau 256 Einträge
```

---

## 4. Lovelace-Card aktualisieren

Lovelace → Karte bearbeiten → die alte Custom-Card durch den Inhalt von
`lovelace/pixcharge-grid-card.js` ersetzen. Neu in der Card:

- **Malprogramm**: Farbpalette (36 Farben), eigener Farbwähler, zuletzt benutzte
  Farben; Werkzeuge Pinsel, Radierer, Füllen, Pipette; Malen per Klick **und**
  Ziehen, Rechtsklick radiert; Rückgängig/Wiederholen (`Strg`+`Z`)
- **„Auf Matrix anzeigen“** sendet den ganzen Zustand (schneller als Einzelpixel),
  **„Matrix laden“** holt die Matrix zurück in den Editor
- **Gemälde**: Name + **Speichern**, Dropdown aller Gemälde, **Öffnen** (lädt ins
  Malprogramm, ohne das Gerät zu verändern), **Anzeigen**, **Löschen**
- **Bilder**: zusätzlich ein **Löschen**-Knopf
- unverändert: Profil-Dropdown, „Energie live“, Live-Werte-Zeile, Helligkeit,
  Kopfstand, Auto-Intervall

Konfiguration:

```yaml
type: custom:pixcharge-grid-card
entity: light.display
title: PixCharge PC-15-1C
profiles_entity: select.profil
cell_size: 20        # Pixelgröße in px (8–40)
live: false          # true = jeder Pixel sofort senden
energy:
  PV: sensor.evcc_pv_power
  Netz: sensor.evcc_grid_power
  Haus: sensor.evcc_home_power
  Batt: sensor.evcc_battery_soc
```

> Die Card malt erst lokal. Erst „Auf Matrix anzeigen“ (oder `live: true`)
> überträgt auf das Powerbank – so bleiben längere Mal-Sessions die BLE-Leitung
> nicht blockiert.

---

## 5. Intervall für die automatische Profil-Aktualisierung

Nach dem Update zeichnet die Integration das aktuell gewählte Profil
selbstständig neu – standardmäßig alle **60 Sekunden**.

Einstellen:

- **Einstellungen → Geräte & Dienste → PixCharge → Optionen** →
  „Profil-Anzeige alle N Sekunden aktualisieren“ (`0` = aus)
- oder per Aktion:

```yaml
service: pixcharge.set_profile_interval
data:
  entity_id: light.display
  interval: 60
```

In der Lovelace-Card gibt es dafür ein Dropdown („Auto: aus“, „alle 30 s“ …
„alle 1 h“). Gesendet werden nur veränderte Pixel, solange die Werte gleich
bleiben, kostet das praktisch nichts.

Der eingestellte Wert steht in den Attributen von `light.display`
(`profile_interval`, `current_profile`).

Besonderer Fall **`Keines`**: Bei diesem Profil hält der Refresh das
Display dauerhaft **aus** – schaltet jemand es manuell an, macht der
nächste Refresh es wieder aus. Ein echtes Profil schaltet das Display
automatisch wieder ein.

---

## 6. Automatische Aktualisierung (optional)

```yaml
automation:
  - alias: "PixCharge: Energieprofil live aktualisieren"
    trigger:
      - platform: time_pattern
        minutes: "/1"
    action:
      - service: pixcharge.show_profile
        data:
          entity_id: light.display
          profile: Energie
```

---

## 7. Fehlerquelle CPU/RAM

`psutil` ist auf HAOS normalerweise vorhanden. Wenn `select.profil` →
`System` trotzdem nur Nullwerte zeigt, prüfe den Log
(Einstellungen → Protokolle) nach `pixcharge`. Fallback der Integration
liest `/proc/stat` und `/proc/meminfo`, das auf HAOS funktioniert.
