"""Profile für Balkenanzeigen auf der PixCharge-Matrix.

Ein Profil ist eine Liste von Balken, z. B. CPU-Last und Speicherauslastung
des Home-Assistant-Hosts als Prozentbalken.
"""

from __future__ import annotations

import json
import logging
import os
import re
import time

LOGGER = logging.getLogger(__name__)

DEFAULT_COLOR = (255, 255, 255)
CPU_COLOR = (255, 204, 0)
MEMORY_COLOR = (0, 200, 255)

DEFAULT_PROFILES: list[dict] = [
    {
        "name": "System",
        "description": "CPU- und Speicherauslastung des HA-Hosts",
        "bars": [
            {"label": "CPU", "metric": "cpu", "maximum": 100, "color": "#ffcc00"},
            {"label": "RAM", "metric": "memory", "maximum": 100, "color": "#00c8ff"},
        ],
    },
    {
        "name": "CPU",
        "bars": [{"label": "CPU", "metric": "cpu", "maximum": 100, "color": "#ffcc00"}],
    },
    {
        "name": "RAM",
        "bars": [{"label": "RAM", "metric": "memory", "maximum": 100, "color": "#00c8ff"}],
    },
    {
        "name": "Energie",
        "description": "Live-Energiestatus aus PV, Netz, Verbrauch und Hausbatterie",
        "bars": [
            {
                "label": "PV",
                "short_label": "P",
                "entity": "sensor.evcc_pv_power",
                "maximum": 10000,
                "color": "#ffd100",
            },
            {
                "label": "Netz",
                "short_label": "N",
                "entity": "sensor.evcc_grid_power",
                "absolute": True,
                "maximum": 10000,
                "color": "#ff6666",
            },
            {
                "label": "Haus",
                "short_label": "H",
                "entity": "sensor.evcc_home_power",
                "maximum": 1000,
                "color": "#66c2ff",
            },
            {
                "label": "Batt",
                "short_label": "B",
                "entity": "sensor.evcc_battery_soc",
                "maximum": 100,
                "color": "#00ff99",
            },
        ],
    },
    {
        "name": "Keines",
        "description": "Keine Anzeige – das Display bleibt aus",
        "off": True,
        "bars": [],
    },
]


def parse_color(value) -> tuple[int, int, int]:
    if value is None:
        return DEFAULT_COLOR
    if isinstance(value, (list, tuple)):
        parts = list(value)
        if len(parts) >= 3:
            return (int(parts[0]) & 0xFF, int(parts[1]) & 0xFF, int(parts[2]) & 0xFF)
    if isinstance(value, dict):
        return (int(value.get("r", 0)) & 0xFF, int(value.get("g", 0)) & 0xFF, int(value.get("b", 0)) & 0xFF)
    s = str(value).strip().lstrip("#")
    if len(s) == 3:
        return tuple(int(c * 2, 16) for c in s)
    if len(s) == 6 and re.fullmatch(r"[0-9a-fA-F]{6}", s):
        return tuple(int(s[i : i + 2], 16) for i in (0, 2, 4))
    parts = [p for p in re.split(r"[,\s]+", s) if p]
    if len(parts) >= 3:
        return (int(parts[0]) & 0xFF, int(parts[1]) & 0xFF, int(parts[2]) & 0xFF)
    return DEFAULT_COLOR


def _system_cpu_percent() -> float:
    try:
        import psutil  # type: ignore

        return max(0.0, min(100.0, float(psutil.cpu_percent(interval=0.1))))
    except Exception:
        pass

    def snapshot() -> tuple[int, int] | None:
        try:
            with open("/proc/stat", encoding="utf-8") as fh:
                line = fh.readline().split()
            if len(line) < 6:
                return None
            idle = int(line[5])
            total = sum(int(x) for x in line[1:])
            return idle, total
        except Exception:
            return None

    s1 = snapshot()
    if s1 is not None:
        time.sleep(0.1)
        s2 = snapshot()
        if s2 is not None:
            total = s2[1] - s1[1]
            idle = s2[0] - s1[0]
            if total > 0:
                return max(0.0, min(100.0, 100.0 * (total - idle) / total))

    try:
        load = float(os.getloadavg()[0])
        cores = int(os.cpu_count() or 1)
        if cores > 0:
            return max(0.0, min(100.0, 100.0 * load / cores))
    except Exception:
        pass

    return 0.0


def _system_memory_percent() -> float:
    try:
        import psutil  # type: ignore

        return max(0.0, min(100.0, float(psutil.virtual_memory().percent)))
    except Exception:
        pass

    try:
        total = 0
        available = None
        free = 0
        with open("/proc/meminfo", encoding="utf-8") as fh:
            for line in fh:
                parts = line.split()
                if len(parts) < 2:
                    continue
                kb = int(parts[1])
                if parts[0] == "MemTotal:":
                    total = kb
                elif parts[0] == "MemAvailable:":
                    available = kb
                elif parts[0] == "MemFree:":
                    free = kb
        if total > 0:
            used = total - (available if available is not None else free)
            return max(0.0, min(100.0, 100.0 * used / total))
    except Exception:
        pass

    return 0.0


def _metric_value(metric: str) -> float:
    metric = metric.lower()
    if metric in {"cpu", "cpu_last", "cpu_last", "processor", "host_cpu"}:
        return _system_cpu_percent()
    if metric in {"memory", "ram", "speicher", "storage", "disk"}:
        return _system_memory_percent()
    return 0.0


def _state_to_float(value) -> float | None:
    if value is None:
        return None
    try:
        return float(value)
    except (TypeError, ValueError):
        return None


class ProfileStore:
    """Speichert Profile und berechnet die aktuellen Balkenwerte."""

    def __init__(self, profiles=None, hass=None) -> None:
        self.hass = hass

        if isinstance(profiles, str):
            try:
                parsed = json.loads(profiles)
            except json.JSONDecodeError:
                parsed = None
        else:
            parsed = profiles

        self._profiles = self._normalize(parsed if parsed else DEFAULT_PROFILES)

    def _normalize(self, profiles: list[dict]) -> list[dict]:
        normalized: list[dict] = []
        for profile in profiles:
            if not isinstance(profile, dict):
                continue

            name = str(profile.get("name") or profile.get("title") or f"Profil {len(normalized) + 1}").strip()
            # "off": True (z. B. Profil "Keines") schaltet das Display aus.
            off = bool(profile.get("off") or profile.get("aus") or profile.get("none"))
            bars_raw = profile.get("bars") or profile.get("balken") or []

            # Kurzform: {"name": "CPU", "cpu": True} wird zu einem Balken.
            if not bars_raw:
                if profile.get("cpu") or profile.get("ram") or profile.get("memory") or profile.get("speicher"):
                    bars_raw = []
                    if profile.get("cpu"):
                        bars_raw.append({"label": "CPU", "metric": "cpu", "maximum": 100, "color": "#ffcc00"})
                    if profile.get("ram") or profile.get("memory") or profile.get("speicher"):
                        bars_raw.append({"label": "RAM", "metric": "memory", "maximum": 100, "color": "#00c8ff"})

            bars: list[dict] = []
            for bar in bars_raw:
                if not isinstance(bar, dict):
                    continue

                label = str(bar.get("label") or bar.get("name") or "Balken").strip()
                short_label = str(bar.get("short_label") or label[:1] or "B").strip()
                metric = str(bar.get("metric") or bar.get("source") or bar.get("type") or "").lower()
                entity = bar.get("entity") or bar.get("sensor")
                maximum_raw = bar.get("maximum", bar.get("max", 100))
                absolute = bool(bar.get("absolute") or bar.get("abs"))

                try:
                    maximum = float(maximum_raw)
                except (TypeError, ValueError):
                    maximum = 100.0

                bars.append(
                    {
                        "label": label,
                        "short_label": short_label,
                        "metric": metric,
                        "entity": entity,
                        "maximum": maximum if maximum > 0 else 100.0,
                        "absolute": absolute,
                        "color": parse_color(bar.get("color")),
                    }
                )

            if bars or off:
                normalized.append({"name": name, "bars": bars, "off": off})

        if not normalized:
            normalized = DEFAULT_PROFILES
        return normalized

    def names(self) -> list[str]:
        return [profile["name"] for profile in self._profiles]

    def get_profile(self, name: str) -> dict | None:
        name = (name or "").strip().lower()
        for profile in self._profiles:
            if profile["name"].lower() == name:
                return profile
        return None

    def is_off(self, name: str) -> bool:
        """True, wenn das Profil das Display ausschaltet (z. B. 'Keines')."""
        profile = self.get_profile(name)
        return bool(profile is not None and profile.get("off"))

    def get_bars(self, name: str) -> list[dict]:
        profile = self.get_profile(name)
        if profile is None:
            raise ValueError(f"Unbekanntes Profil: {name!r}")

        bars: list[dict] = []
        for bar in profile["bars"]:
            maximum = float(bar.get("maximum", 100))
            raw = None

            if bar.get("entity") and self.hass is not None:
                entity_id = str(bar["entity"])
                state = self.hass.states.get(entity_id)
                if state is not None and state.state not in ("unavailable", "unknown"):
                    raw = _state_to_float(state.state)

            if raw is None and bar.get("metric"):
                raw = _metric_value(bar["metric"])

            if raw is None:
                raw = 0.0

            raw = float(raw)
            if bar.get("absolute"):
                raw = abs(raw)

            percent = max(0.0, min(100.0, 100.0 * raw / maximum))
            bars.append(
                {
                    "label": bar.get("label", "Balken"),
                    "value": raw,
                    "maximum": maximum,
                    "percent": percent,
                    "color": bar.get("color") or (CPU_COLOR if bar.get("metric") == "cpu" else DEFAULT_COLOR),
                }
            )

        return bars
