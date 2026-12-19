"""Home Assistant Integration für das ORICO PixCharge Power Bank PC-15-1C.

16x16-RGB-Pixelmatrix, per Bluetooth LE (iPIXEL-Color-Protokoll):
- einzeln eingefärbte Pixel (Aktionen oder Lovelace-Card)
- Gesamt-Helligkeit (Schieberegler)
- Bild-Upload und Auswahl gespeicherter Bilder per Dropdown
- Gemälde: den Zustand der Lovelace-Pixelmalerei speichern, wieder laden und löschen
"""

from __future__ import annotations

import asyncio
import base64
import logging
import re
from datetime import datetime

from bleak.exc import BleakError
from homeassistant.config_entries import ConfigEntry
from homeassistant.core import (
    HomeAssistant,
    ServiceCall,
    ServiceResponse,
    SupportsResponse,
)
from homeassistant.exceptions import HomeAssistantError
from homeassistant.helpers.entity_registry import async_get as async_get_entity_registry

from .ble import ImageStore, PixChargeDevice
from .const import (
    CONF_ADDRESS,
    CONF_HEIGHT,
    CONF_PIXEL_MAP,
    CONF_PROFILE_INTERVAL,
    CONF_PROFILES,
    CONF_RECONNECT_INTERVAL,
    CONF_REMOTE_URL,
    CONF_WIDTH,
    DEFAULT_PROFILE,
    DEFAULT_PROFILE_INTERVAL,
    DEFAULT_RECONNECT_INTERVAL,
    DOMAIN,
    IMAGES_DIR,
    MAX_PROFILE_INTERVAL,
    MIN_PROFILE_INTERVAL,
    PAINTINGS_DIR,
    PIXEL_MAP_NONE,
    SERVICE_UUID,
)
from .profiles import ProfileStore

LOGGER = logging.getLogger(__name__)

PLATFORMS = ["light", "select"]


def parse_color(value) -> tuple[int, int, int]:
    """Farbe aus "#ff8800", "ff8800", "255,136,0" oder [r, g, b] holen."""
    if isinstance(value, (list, tuple)):
        r, g, b = value[0], value[1], value[2]
        return (int(r) & 0xFF, int(g) & 0xFF, int(b) & 0xFF)
    if isinstance(value, dict):
        return (int(value.get("r", 0)) & 0xFF, int(value.get("g", 0)) & 0xFF, int(value.get("b", 0)) & 0xFF)
    if isinstance(value, str):
        s = value.strip().lstrip("#")
        if len(s) == 3:
            return tuple(int(c * 2, 16) for c in s)
        if len(s) == 6:
            return tuple(int(s[i : i + 2], 16) for i in (0, 2, 4))
        if "," in s:
            parts = [int(p) for p in s.split(",")]
            if len(parts) == 3:
                return (parts[0] & 0xFF, parts[1] & 0xFF, parts[2] & 0xFF)
    raise ValueError(f"Unbekanntes Farbformat: {value!r}")


def parse_matrix(raw, expected: int) -> list[tuple[int, int, int]]:
    """Pixelliste für set_matrix / save_painting, zeilenweise von links oben.

    Akzeptiert eine Liste von Farben ("#rrggbb" oder [r, g, b]) oder einen
    String mit #-Farben. Es müssen genau `expected` Pixel sein.
    """
    if isinstance(raw, str):
        parts = re.findall(r"#[0-9a-fA-F]{3,8}", raw)
        if not parts:
            parts = [p for p in re.split(r"[;\s]+", raw.strip()) if p]
    elif isinstance(raw, (list, tuple)):
        parts = list(raw)
    else:
        raise ValueError(f"Unbekanntes Matrixformat: {type(raw).__name__}")
    if len(parts) != expected:
        raise ValueError(f"Erwartet {expected} Pixel, erhalten: {len(parts)}")
    return [parse_color(part) for part in parts]


def _default_painting_name() -> str:
    return datetime.now().strftime("gemalde_%Y-%m-%d_%H%M%S")


def _profile_interval_from_entry(entry: ConfigEntry) -> int:
    """Intervall aus Optionen (Vorrang) oder Einrichtung lesen. 0 = ausgeschaltet."""
    raw = entry.options.get(
        CONF_PROFILE_INTERVAL,
        entry.data.get(CONF_PROFILE_INTERVAL, DEFAULT_PROFILE_INTERVAL),
    )
    try:
        interval = int(raw)
    except (TypeError, ValueError):
        interval = DEFAULT_PROFILE_INTERVAL
    if interval <= 0:
        return 0
    return max(MIN_PROFILE_INTERVAL, min(MAX_PROFILE_INTERVAL, interval))


async def _restart_profile_refresh(hass: HomeAssistant, data: dict) -> None:
    """Hintergrundtask, der die aktuelle Profil-Anzeige in einem Intervall neu zeichnet."""
    task = data.get("profile_refresh_task")
    if task is not None:
        task.cancel()
        data["profile_refresh_task"] = None

    interval = int(data.get("profile_interval", 0) or 0)
    if interval <= 0:
        LOGGER.info("PixCharge: automatische Profil-Aktualisierung ausgeschaltet")
        return

    device = data["device"]
    profiles = data["profiles"]

    async def _loop() -> None:
        while True:
            await asyncio.sleep(interval)
            profile = data.get("current_profile") or DEFAULT_PROFILE
            try:
                if not device.is_connected():
                    if not await device.connect_if_needed():
                        continue
                if profiles.is_off(profile):
                    # 'Keines': Display bleibt aus – auch wenn jemand es
                    # manuell wieder angeknipst hat.
                    await device.show_off()
                else:
                    bars = await hass.async_add_executor_job(profiles.get_bars, profile)
                    if bars:
                        await device.show_profile(bars)
            except asyncio.CancelledError:
                break
            except Exception as err:
                LOGGER.debug(
                    "PixCharge: automatische Profil-Aktualisierung '%s' fehlgeschlagen: %s",
                    profile,
                    err,
                )

    data["profile_refresh_task"] = asyncio.create_task(_loop())
    LOGGER.info(
        "PixCharge: Profil-Anzeige wird alle %s Sekunden aktualisiert", interval
    )


async def async_setup(hass: HomeAssistant, config: dict) -> bool:
    """Domäne + Aktionen registrieren."""
    hass.data.setdefault(DOMAIN, {})

    def _data_for_call(call: ServiceCall) -> list[dict]:
        entity_id = call.data.get("entity_id")
        if entity_id is None:
            return list(hass.data[DOMAIN].values())
        registry = async_get_entity_registry(hass)
        ids = [entity_id] if isinstance(entity_id, str) else list(entity_id)
        entries: list[dict] = []
        for eid in ids:
            entity = registry.async_get(eid)
            if entity is None or entity.config_entry_id is None:
                raise HomeAssistantError(f"Unbekannte Entity: {eid}")
            data = hass.data[DOMAIN].get(entity.config_entry_id)
            if data is None:
                raise HomeAssistantError(f"Entity {eid} gehört zu keinem PixCharge-Gerät")
            entries.append(data)
        return entries

    def _devices_for_call(call: ServiceCall) -> list[PixChargeDevice]:
        return [data["device"] for data in _data_for_call(call)]

    async def handle_set_pixel(call: ServiceCall) -> None:
        color = parse_color(call.data["color"])
        x, y = int(call.data["x"]), int(call.data["y"])
        for device in _devices_for_call(call):
            try:
                await device.set_pixel(x, y, color)
            except ValueError as err:
                raise HomeAssistantError(str(err)) from err
            except BleakError as err:
                raise HomeAssistantError(f"Gerät nicht erreichbar: {err}") from err

    async def handle_fill(call: ServiceCall) -> None:
        color = parse_color(call.data["color"])
        for device in _devices_for_call(call):
            try:
                await device.fill(color)
            except BleakError as err:
                raise HomeAssistantError(f"Gerät nicht erreichbar: {err}") from err

    async def handle_clear(call: ServiceCall) -> None:
        for device in _devices_for_call(call):
            try:
                await device.clear()
            except BleakError as err:
                raise HomeAssistantError(f"Gerät nicht erreichbar: {err}") from err

    async def handle_set_brightness(call: ServiceCall) -> None:
        for device in _devices_for_call(call):
            try:
                await device.set_brightness(int(call.data["brightness"]))
            except BleakError as err:
                raise HomeAssistantError(f"Gerät nicht erreichbar: {err}") from err

    async def handle_upside_down(call: ServiceCall) -> None:
        for device in _devices_for_call(call):
            try:
                await device.set_upside_down(bool(call.data["enabled"]))
            except BleakError as err:
                raise HomeAssistantError(f"Gerät nicht erreichbar: {err}") from err

    async def handle_upload_image(call: ServiceCall) -> None:
        image_b64 = call.data.get("image")
        path = call.data.get("path")
        name = call.data.get("name")
        if not image_b64 and not path:
            raise HomeAssistantError("Entweder 'image' (Base64) oder 'path' ist erforderlich")
        if image_b64:
            raw = image_b64.split("base64,")[-1]
            try:
                data = base64.b64decode(raw)
            except Exception as err:
                raise HomeAssistantError(f"Base64-Bild kann nicht gelesen werden: {err}") from err
        else:
            try:
                with open(path, "rb") as fh:
                    data = fh.read()
            except OSError as err:
                raise HomeAssistantError(f"Datei nicht lesbar: {err}") from err
            if name is None:
                name = path.rsplit("/", 1)[-1]
        for device in _devices_for_call(call):
            try:
                saved = await device.display_image_bytes(data, name)
                LOGGER.info("Bild '%s' auf PixCharge %s angezeigt", saved or name, device.address)
            except BleakError as err:
                raise HomeAssistantError(f"Gerät nicht erreichbar: {err}") from err
            except Exception as err:
                raise HomeAssistantError(f"Bild konnte nicht angezeigt werden: {err}") from err

    async def handle_show_image(call: ServiceCall) -> None:
        name = call.data["name"]
        for device in _devices_for_call(call):
            try:
                await device.show_saved_image(name)
            except OSError as err:
                raise HomeAssistantError(f"Bild '{name}' nicht gefunden: {err}") from err
            except BleakError as err:
                raise HomeAssistantError(f"Gerät nicht erreichbar: {err}") from err

    async def handle_delete_image(call: ServiceCall) -> None:
        name = call.data["name"]
        for device in _devices_for_call(call):
            try:
                await device.delete_image(name)
            except OSError as err:
                raise HomeAssistantError(f"Bild '{name}' nicht gefunden: {err}") from err
            except ValueError as err:
                raise HomeAssistantError(str(err)) from err
            await device.update_entities()
        LOGGER.info("PixCharge: Bild '%s' gelöscht", name)

    async def handle_set_matrix(call: ServiceCall) -> None:
        """Ganze Matrix aus einer Pixelliste setzen (Paint-Editor der Lovelace-Card)."""
        raw = call.data.get("colors", call.data.get("matrix"))
        if raw is None:
            raise HomeAssistantError("'colors' ist erforderlich: Liste von Farben, zeilenweise")
        for device in _devices_for_call(call):
            try:
                colors = parse_matrix(raw, device.width * device.height)
                await device.set_matrix(colors)
            except ValueError as err:
                raise HomeAssistantError(str(err)) from err
            except BleakError as err:
                raise HomeAssistantError(f"Gerät nicht erreichbar: {err}") from err
            await device.update_entities()

    async def handle_save_painting(call: ServiceCall) -> None:
        """Aktuellen Zustand (oder die übergebenen Pixel) als Gemälde speichern."""
        name = call.data.get("name") or _default_painting_name()
        raw = call.data.get("colors", call.data.get("matrix"))
        for device in _devices_for_call(call):
            colors = None
            if raw is not None:
                try:
                    colors = parse_matrix(raw, device.width * device.height)
                except ValueError as err:
                    raise HomeAssistantError(str(err)) from err
            try:
                saved = await device.save_painting(name, colors)
            except ValueError as err:
                raise HomeAssistantError(str(err)) from err
            except OSError as err:
                raise HomeAssistantError(f"Gemälde konnte nicht gespeichert werden: {err}") from err
            await device.update_entities()
            LOGGER.info("PixCharge: Gemälde '%s' gespeichert", saved)

    async def handle_show_painting(call: ServiceCall) -> None:
        name = call.data["name"]
        for device in _devices_for_call(call):
            try:
                await device.show_painting(name)
            except OSError as err:
                raise HomeAssistantError(f"Gemälde '{name}' nicht gefunden: {err}") from err
            except ValueError as err:
                raise HomeAssistantError(str(err)) from err
            except BleakError as err:
                raise HomeAssistantError(f"Gerät nicht erreichbar: {err}") from err
            await device.update_entities()

    async def handle_delete_painting(call: ServiceCall) -> None:
        name = call.data["name"]
        for device in _devices_for_call(call):
            try:
                await device.delete_painting(name)
            except OSError as err:
                raise HomeAssistantError(f"Gemälde '{name}' nicht gefunden: {err}") from err
            except ValueError as err:
                raise HomeAssistantError(str(err)) from err
            await device.update_entities()
        LOGGER.info("PixCharge: Gemälde '%s' gelöscht", name)

    async def handle_get_painting(call: ServiceCall) -> ServiceResponse:
        """Pixel eines Gemäldes zurückgeben – die Card lädt damit ins Malprogramm."""
        name = call.data["name"]
        device = _devices_for_call(call)[0]
        try:
            pixels = await device.load_painting_pixels(name)
        except OSError as err:
            raise HomeAssistantError(f"Gemälde '{name}' nicht gefunden: {err}") from err
        except ValueError as err:
            raise HomeAssistantError(str(err)) from err
        return {
            "name": name,
            "width": device.width,
            "height": device.height,
            "colors": [f"#{r:02x}{g:02x}{b:02x}" for r, g, b in pixels],
        }

    async def handle_show_profile(call: ServiceCall) -> None:
        profile = call.data.get("profile")
        values = call.data.get("values")

        bars: list[dict] = []
        maximum = float(call.data.get("maximum", 100.0) or 100.0)
        labels = call.data.get("labels") or []
        colors = call.data.get("colors") or []

        entries = _data_for_call(call)

        if values:
            vals = _values(call)
            for i, raw in enumerate(vals):
                label = str(labels[i]) if i < len(labels) else f"Balken {i + 1}"
                color = colors[i] if i < len(colors) else None
                try:
                    value = float(raw)
                except (TypeError, ValueError):
                    value = 0.0
                bars.append(
                    {
                        "label": label,
                        "value": value,
                        "maximum": maximum,
                        "percent": max(0.0, min(100.0, 100.0 * value / maximum)),
                        "color": parse_color(color) if color is not None else None,
                    }
                )
        elif profile or not values:
            profile_name = profile or DEFAULT_PROFILE
            for data in entries:
                bars = await hass.async_add_executor_job(data["profiles"].get_bars, profile_name)
                data["current_profile"] = profile_name
                break

        for data in entries:
            try:
                await data["device"].show_profile(bars)
            except BleakError as err:
                raise HomeAssistantError(f"Gerät nicht erreichbar: {err}") from err

    async def handle_set_profile_interval(call: ServiceCall) -> None:
        """Automatische Profil-Aktualisierung: alle N Sekunden, 0 = aus."""
        try:
            interval = int(call.data.get("interval", 0))
        except (TypeError, ValueError) as err:
            raise HomeAssistantError(f"Ungültiges Intervall: {call.data.get('interval')!r}") from err

        if interval < 0:
            raise HomeAssistantError("interval muss 0 (aus) oder eine Zahl in Sekunden sein")
        if 0 < interval < MIN_PROFILE_INTERVAL:
            interval = MIN_PROFILE_INTERVAL
        if interval > MAX_PROFILE_INTERVAL:
            interval = MAX_PROFILE_INTERVAL

        for data in _data_for_call(call):
            data["profile_interval"] = interval
            await _restart_profile_refresh(hass, data)
            await data["device"].update_entities()
        LOGGER.info("PixCharge: Profil-Intervall auf %s Sekunden gesetzt", interval)

    def _thresholds(call: ServiceCall) -> tuple[float, float] | None:
        raw = call.data.get("thresholds")
        if raw is None:
            return None
        if isinstance(raw, (list, tuple)):
            parts = [float(v) for v in raw]
        else:
            parts = [
                float(p)
                for p in str(raw).replace("[", "").replace("]", "").split(",")
                if p.strip()
            ]
        return (parts[0], parts[1]) if len(parts) >= 2 else None

    def _values(call: ServiceCall) -> list[float]:
        raw = call.data["values"]
        if isinstance(raw, (list, tuple)):
            return [float(v) for v in raw]
        return [float(p) for p in str(raw).replace("[", "").replace("]", "").split(",") if p.strip()]

    async def handle_show_level(call: ServiceCall) -> None:
        color = parse_color(call.data["color"]) if call.data.get("color") else None
        for device in _devices_for_call(call):
            try:
                await device.show_level(
                    float(call.data["value"]),
                    maximum=float(call.data.get("maximum", 100.0)),
                    minimum=float(call.data.get("minimum", 0.1)),
                    scale=call.data.get("scale", "log"),
                    thresholds=_thresholds(call),
                    color=color,
                )
            except BleakError as err:
                raise HomeAssistantError(f"Gerät nicht erreichbar: {err}") from err

    async def handle_show_histogram(call: ServiceCall) -> None:
        color = parse_color(call.data["color"]) if call.data.get("color") else None
        for device in _devices_for_call(call):
            try:
                await device.show_histogram(
                    _values(call),
                    maximum=call.data.get("maximum"),
                    thresholds=_thresholds(call),
                    color=color,
                )
            except BleakError as err:
                raise HomeAssistantError(f"Gerät nicht erreichbar: {err}") from err

    async def handle_refresh(call: ServiceCall) -> None:
        for device in _devices_for_call(call):
            try:
                await device.refresh()
            except BleakError as err:
                raise HomeAssistantError(f"Gerät nicht erreichbar: {err}") from err

    async def handle_show_number(call: ServiceCall) -> None:
        color = parse_color(call.data["color"]) if call.data.get("color") else (0, 255, 0)
        decimals = call.data.get("decimals")
        for device in _devices_for_call(call):
            try:
                await device.show_number(
                    call.data["value"],
                    decimals=int(decimals) if decimals is not None else None,
                    color=color,
                    text=call.data.get("text"),
                )
            except BleakError as err:
                raise HomeAssistantError(f"Gerät nicht erreichbar: {err}") from err

    async def handle_show_gauge(call: ServiceCall) -> None:
        color = parse_color(call.data["color"]) if call.data.get("color") else None
        for device in _devices_for_call(call):
            try:
                await device.show_gauge(
                    float(call.data["value"]),
                    maximum=float(call.data.get("maximum", 100.0)),
                    minimum=float(call.data.get("minimum", 0.1)),
                    scale=call.data.get("scale", "log"),
                    thresholds=_thresholds(call),
                    color=color,
                )
            except BleakError as err:
                raise HomeAssistantError(f"Gerät nicht erreichbar: {err}") from err

    hass.services.async_register(DOMAIN, "set_pixel", handle_set_pixel)
    hass.services.async_register(DOMAIN, "fill", handle_fill)
    hass.services.async_register(DOMAIN, "clear", handle_clear)
    hass.services.async_register(DOMAIN, "set_brightness", handle_set_brightness)
    hass.services.async_register(DOMAIN, "show_level", handle_show_level)
    hass.services.async_register(DOMAIN, "show_histogram", handle_show_histogram)
    hass.services.async_register(DOMAIN, "show_number", handle_show_number)
    hass.services.async_register(DOMAIN, "show_gauge", handle_show_gauge)
    hass.services.async_register(DOMAIN, "show_profile", handle_show_profile)
    hass.services.async_register(DOMAIN, "set_profile_interval", handle_set_profile_interval)
    hass.services.async_register(DOMAIN, "refresh", handle_refresh)
    hass.services.async_register(DOMAIN, "upside_down", handle_upside_down)
    hass.services.async_register(DOMAIN, "upload_image", handle_upload_image)
    hass.services.async_register(DOMAIN, "show_image", handle_show_image)
    hass.services.async_register(DOMAIN, "delete_image", handle_delete_image)
    hass.services.async_register(DOMAIN, "set_matrix", handle_set_matrix)
    hass.services.async_register(DOMAIN, "save_painting", handle_save_painting)
    hass.services.async_register(DOMAIN, "show_painting", handle_show_painting)
    hass.services.async_register(DOMAIN, "delete_painting", handle_delete_painting)
    hass.services.async_register(
        DOMAIN,
        "get_painting",
        handle_get_painting,
        supports_response=SupportsResponse.ONLY,
    )
    return True


async def async_setup_entry(hass: HomeAssistant, entry: ConfigEntry) -> bool:
    """Ein PixCharge-Gerät einrichten."""
    images = ImageStore(hass.config.config_dir, IMAGES_DIR)
    paintings = ImageStore(hass.config.config_dir, PAINTINGS_DIR)
    await images.refresh()
    await paintings.refresh()
    profiles = ProfileStore(
        entry.options.get(CONF_PROFILES, entry.data.get(CONF_PROFILES)),
        hass=hass,
    )
    device = PixChargeDevice(
        entry.data[CONF_ADDRESS],
        entry.title,
        entry.data.get(CONF_WIDTH, 16),
        entry.data.get(CONF_HEIGHT, 16),
        images=images,
        paintings=paintings,
        remote_url=entry.data.get(CONF_REMOTE_URL) or None,
        pixel_map=entry.data.get(CONF_PIXEL_MAP, PIXEL_MAP_NONE),
        hass=hass,
    )
    data = {
        "device": device,
        "images": images,
        "paintings": paintings,
        "profiles": profiles,
        "ble_callback_cancel": None,
        "profile_refresh_task": None,
        "current_profile": None,
        "reconnect_interval": int(
            entry.options.get(
                CONF_RECONNECT_INTERVAL,
                entry.data.get(CONF_RECONNECT_INTERVAL, DEFAULT_RECONNECT_INTERVAL),
            )
        ),
        "profile_interval": _profile_interval_from_entry(entry),
    }
    hass.data[DOMAIN][entry.entry_id] = data

    try:
        await device.connect()
        LOGGER.info("PixCharge %s verbunden", device.address)
    except Exception as err:
        LOGGER.warning(
            "Initiale Verbindung zu PixCharge %s fehlgeschlagen (%s). "
            "Die Integration verbindet sich automatisch neu, sobald das Gerät sichtbar ist.",
            device.address,
            err,
        )

    await hass.config_entries.async_forward_entry_setups(entry, PLATFORMS)

    device.start_auto_reconnect(data["reconnect_interval"])
    await _restart_profile_refresh(hass, data)

    try:
        from homeassistant.components.bluetooth.api import async_register_callback
        from homeassistant.components.bluetooth.const import BluetoothScanningMode

        def _on_pixcharge_advertisement(service_info, change=None):
            uuids = [u.lower() for u in getattr(service_info, "service_uuids", [])]
            if device._matches(getattr(service_info, "name", ""), uuids):
                hass.async_create_task(device.connect_if_needed())

        data["ble_callback_cancel"] = async_register_callback(
            hass,
            _on_pixcharge_advertisement,
            {"service_uuid": SERVICE_UUID},
            BluetoothScanningMode.PASSIVE,
        )
    except Exception as err:
        LOGGER.debug("HA-Bluetooth-Wiederverbindung nicht verfügbar: %s", err)

    return True


async def async_unload_entry(hass: HomeAssistant, entry: ConfigEntry) -> bool:
    unload_ok = await hass.config_entries.async_unload_platforms(entry, PLATFORMS)
    if unload_ok:
        data = hass.data[DOMAIN].pop(entry.entry_id, None)
        if data:
            device = data.get("device")
            if device:
                device.stop_auto_reconnect()

            refresh_task = data.get("profile_refresh_task")
            if refresh_task is not None:
                refresh_task.cancel()

            cancel_callback = data.get("ble_callback_cancel")
            if callable(cancel_callback):
                try:
                    cancel_callback()
                except Exception:
                    pass

            if device:
                await device.disconnect()
    return unload_ok
