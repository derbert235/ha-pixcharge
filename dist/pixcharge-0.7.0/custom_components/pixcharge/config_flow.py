"""Config-Flow für die PixCharge-Integration (PC-15-1C)."""

from __future__ import annotations

import json
import re
from typing import Any

import voluptuous as vol
from bleak.exc import BleakError

from homeassistant.components.bluetooth.api import async_discovered_service_info
from homeassistant.components.bluetooth.models import BluetoothServiceInfoBleak
from homeassistant.config_entries import ConfigEntry, ConfigFlow

try:
    from homeassistant.config_entries import OptionsFlow
except ImportError:  # very old HA fallback
    OptionsFlow = None

try:
    from homeassistant.config_entries import ConfigFlowResult
except ImportError:  # HA < 2024.4
    ConfigFlowResult = Any

from .ble import PixChargeDevice
from .const import (
    CONF_ADDRESS,
    CONF_HEIGHT,
    CONF_PIXEL_MAP,
    CONF_PROFILE_INTERVAL,
    CONF_PROFILES,
    CONF_PROFILES_JSON,
    CONF_RECONNECT_INTERVAL,
    CONF_REMOTE_URL,
    CONF_WIDTH,
    DEFAULT_HEIGHT,
    DEFAULT_PROFILE_INTERVAL,
    DEFAULT_RECONNECT_INTERVAL,
    DEFAULT_WIDTH,
    DOMAIN,
    MAX_PROFILE_INTERVAL,
    MIN_PROFILE_INTERVAL,
    NAME_PREFIXES,
    PIXEL_MAPS,
    PIXEL_MAP_NONE,
    SERVICE_UUID,
)

MAC_RE = re.compile(r"^[0-9A-Fa-f]{2}(:[0-9A-Fa-f]{2}){5}$")
UUID_RE = re.compile(r"^[0-9A-Fa-f]{8}(-[0-9A-Fa-f]{4}){3}-[0-9A-Fa-f]{12}$")


def _current_profiles_json(entry: ConfigEntry | None) -> str:
    if entry is None:
        return ""
    raw = entry.options.get(CONF_PROFILES, entry.data.get(CONF_PROFILES, ""))
    if isinstance(raw, list):
        return json.dumps(raw)
    return str(raw or "")


def _parse_profiles_json(raw: str) -> tuple[list[dict] | None, str | None]:
    if not raw:
        return None, None
    try:
        parsed = json.loads(raw)
    except json.JSONDecodeError:
        return None, "invalid_profiles"
    if not isinstance(parsed, list):
        return None, "invalid_profiles"
    return parsed, None


if OptionsFlow is not None:
    class PixChargeOptionsFlow(OptionsFlow):
        """Optionen einer bestehenden PixCharge-Instanz."""

        async def async_step_init(
            self, user_input: dict[str, Any] | None = None
        ) -> ConfigFlowResult:
            errors: dict[str, str] = {}

            if user_input is not None:
                reconnect_interval = int(
                    user_input.get(CONF_RECONNECT_INTERVAL, DEFAULT_RECONNECT_INTERVAL)
                )
                if reconnect_interval < 5:
                    reconnect_interval = 5

                profile_interval = int(
                    user_input.get(CONF_PROFILE_INTERVAL, DEFAULT_PROFILE_INTERVAL)
                )
                if profile_interval < 0:
                    profile_interval = 0
                elif profile_interval < MIN_PROFILE_INTERVAL:
                    profile_interval = MIN_PROFILE_INTERVAL
                elif profile_interval > MAX_PROFILE_INTERVAL:
                    profile_interval = MAX_PROFILE_INTERVAL

                profiles_json = (user_input.get(CONF_PROFILES_JSON) or "").strip()
                _, error = _parse_profiles_json(profiles_json)
                if error:
                    errors[CONF_PROFILES_JSON] = error

                if not errors:
                    data = {
                        CONF_RECONNECT_INTERVAL: reconnect_interval,
                        CONF_PROFILE_INTERVAL: profile_interval,
                        CONF_PROFILES: profiles_json,
                    }
                    try:
                        self.hass.config_entries.async_schedule_reload(
                            self.config_entry.entry_id
                        )
                    except Exception:  # pragma: no cover
                        pass
                    return self.async_create_entry(title="", data=data)

            default_interval = int(
                self.config_entry.options.get(
                    CONF_RECONNECT_INTERVAL,
                    self.config_entry.data.get(CONF_RECONNECT_INTERVAL, DEFAULT_RECONNECT_INTERVAL),
                )
            )
            default_profile_interval = int(
                self.config_entry.options.get(
                    CONF_PROFILE_INTERVAL,
                    self.config_entry.data.get(CONF_PROFILE_INTERVAL, DEFAULT_PROFILE_INTERVAL),
                )
            )

            return self.async_show_form(
                step_id="init",
                data_schema=vol.Schema(
                    {
                        vol.Optional(
                            CONF_RECONNECT_INTERVAL,
                            default=default_interval,
                            description="Auto-Reconnect alle N Sekunden (Standard: 30)",
                        ): vol.All(int, vol.Range(min=5, max=300)),
                        vol.Optional(
                            CONF_PROFILE_INTERVAL,
                            default=default_profile_interval,
                            description="Profil-Anzeige alle N Sekunden aktualisieren (0 = aus, Standard: 60)",
                        ): vol.All(int, vol.Range(min=0, max=MAX_PROFILE_INTERVAL)),
                        vol.Optional(
                            CONF_PROFILES_JSON,
                            default=_current_profiles_json(self.config_entry),
                            description="Optionale Profile als JSON, z. B. [{\"name\":\"System\",\"bars\":[...]}]",
                        ): str,
                    }
                ),
                errors=errors,
            )


def _is_supported(info: BluetoothServiceInfoBleak) -> bool:
    name = (info.name or "").lower()
    if any(name.startswith(prefix) for prefix in NAME_PREFIXES):
        return True
    return SERVICE_UUID in (uuid.lower() for uuid in info.service_uuids)


class PixChargeConfigFlow(ConfigFlow, domain=DOMAIN):
    """Einrichtung: discoveredes Gerät auswählen oder MAC manuell angeben."""

    VERSION = 1

    def __init__(self) -> None:
        self._discovered: dict[str, BluetoothServiceInfoBleak] = {}

    @staticmethod
    def async_get_options_flow(config_entry: ConfigEntry) -> OptionsFlow | None:
        if OptionsFlow is None:
            return None
        return PixChargeOptionsFlow()

    async def async_step_bluetooth(
        self, discovery_info: BluetoothServiceInfoBleak
    ) -> ConfigFlowResult:
        """Handle discovered BLE device."""
        if not _is_supported(discovery_info):
            return self.async_abort(reason="not_supported")
        await self.async_set_unique_id(discovery_info.address)
        self._abort_if_unique_id_configured()
        self._discovered[discovery_info.address] = discovery_info
        self.context["title_placeholders"] = {
            "name": discovery_info.name or discovery_info.address
        }
        return await self.async_step_user()

    async def async_step_user(
        self, user_input: dict[str, Any] | None = None
    ) -> ConfigFlowResult:
        errors: dict[str, str] = {}

        if user_input is not None:
            address = user_input[CONF_ADDRESS].strip()
            remote_url = (user_input.get(CONF_REMOTE_URL) or "").strip()

            reconnect_interval = int(user_input.get(CONF_RECONNECT_INTERVAL, DEFAULT_RECONNECT_INTERVAL))
            if reconnect_interval < 5:
                reconnect_interval = 5

            profile_interval = int(user_input.get(CONF_PROFILE_INTERVAL, DEFAULT_PROFILE_INTERVAL))
            if profile_interval < 0:
                profile_interval = 0
            elif profile_interval < MIN_PROFILE_INTERVAL:
                profile_interval = MIN_PROFILE_INTERVAL
            elif profile_interval > MAX_PROFILE_INTERVAL:
                profile_interval = MAX_PROFILE_INTERVAL

            profiles_json = (user_input.get(CONF_PROFILES_JSON) or "").strip()
            if profiles_json:
                try:
                    profiles = json.loads(profiles_json)
                    if not isinstance(profiles, list):
                        errors[CONF_PROFILES_JSON] = "invalid_profiles"
                except json.JSONDecodeError:
                    errors[CONF_PROFILES_JSON] = "invalid_profiles"
                    profiles = None

            if address.lower() == "auto":
                address = "auto"
            if address != "auto" and not (MAC_RE.match(address) or UUID_RE.match(address)):
                errors["base"] = "invalid_address"
            elif remote_url and not remote_url.startswith(("http://", "https://")):
                errors[CONF_REMOTE_URL] = "invalid_bridge_url"
            else:
                await self.async_set_unique_id(address)
                self._abort_if_unique_id_configured()
                info = self._discovered.get(address)
                title = (info.name if info else None) or "PixCharge Power Bank"
                device = PixChargeDevice(
                    address,
                    title,
                    user_input.get(CONF_WIDTH, DEFAULT_WIDTH),
                    user_input.get(CONF_HEIGHT, DEFAULT_HEIGHT),
                    remote_url=remote_url or None,
                    pixel_map=user_input.get(CONF_PIXEL_MAP, PIXEL_MAP_NONE),
                )
                try:
                    await device.connect()
                    await device.disconnect()
                except BleakError:
                    errors["base"] = "cannot_connect"
                except Exception:  # pragma: no cover
                    errors["base"] = "unknown"
                else:
                    entry_data = {
                        CONF_ADDRESS: address,
                        CONF_WIDTH: user_input.get(CONF_WIDTH, DEFAULT_WIDTH),
                        CONF_HEIGHT: user_input.get(CONF_HEIGHT, DEFAULT_HEIGHT),
                        CONF_REMOTE_URL: remote_url,
                        CONF_PIXEL_MAP: user_input.get(CONF_PIXEL_MAP, PIXEL_MAP_NONE),
                        CONF_RECONNECT_INTERVAL: reconnect_interval,
                        CONF_PROFILE_INTERVAL: profile_interval,
                    }
                    if profiles_json:
                        entry_data[CONF_PROFILES] = profiles_json

                    return self.async_create_entry(
                        title=title,
                        data=entry_data,
                    )

        # Geräte über die Bluetooth-Integration suchen
        if not self._discovered:
            for info in async_discovered_service_info(self.hass):
                if (
                    _is_supported(info)
                    and info.address not in self._async_current_ids()
                ):
                    self._discovered[info.address] = info

        if self._discovered:
            schema = {
                vol.Required(
                    CONF_ADDRESS,
                    description="PixCharge-Gerät auswählen",
                ): vol.In(
                    {
                        addr: f"{info.name or addr} ({addr})"
                        for addr, info in self._discovered.items()
                    }
                ),
                vol.Optional(CONF_WIDTH, default=DEFAULT_WIDTH): int,
                vol.Optional(CONF_HEIGHT, default=DEFAULT_HEIGHT): int,
                vol.Optional(
                    CONF_PIXEL_MAP,
                    default=PIXEL_MAP_NONE,
                    description="Koordinaten-Mapping: 'none' = Standard für PC-15-1C (x = Spalte, y = Zeile)",
                ): vol.In(PIXEL_MAPS),
                vol.Optional(
                    CONF_RECONNECT_INTERVAL,
                    default=DEFAULT_RECONNECT_INTERVAL,
                    description="Auto-Reconnect alle N Sekunden (Standard: 30)",
                ): vol.All(int, vol.Range(min=5, max=300)),
                vol.Optional(
                    CONF_PROFILE_INTERVAL,
                    default=DEFAULT_PROFILE_INTERVAL,
                    description="Profil-Anzeige alle N Sekunden aktualisieren (0 = aus, Standard: 60)",
                ): vol.All(int, vol.Range(min=0, max=MAX_PROFILE_INTERVAL)),
                vol.Optional(
                    CONF_PROFILES_JSON,
                    default="",
                    description="Optionale Profile als JSON, z. B. [{\"name\":\"System\",\"bars\":[...]}]",
                ): str,
                vol.Optional(
                    CONF_REMOTE_URL,
                    default="",
                    description="Optional: HTTP-Adresse der BLE-Brücke (Remote-Betrieb)",
                ): str,
            }
        else:
            schema = {
                vol.Required(
                    CONF_ADDRESS,
                    description="MAC-Adresse des Powerbanks (z. B. AA:BB:CC:DD:EE:FF) oder 'auto'",
                ): str,
                vol.Optional(CONF_WIDTH, default=DEFAULT_WIDTH): int,
                vol.Optional(CONF_HEIGHT, default=DEFAULT_HEIGHT): int,
                vol.Optional(
                    CONF_PIXEL_MAP,
                    default=PIXEL_MAP_NONE,
                    description="Koordinaten-Mapping: 'none' = Standard für PC-15-1C (x = Spalte, y = Zeile)",
                ): vol.In(PIXEL_MAPS),
                vol.Optional(
                    CONF_RECONNECT_INTERVAL,
                    default=DEFAULT_RECONNECT_INTERVAL,
                    description="Auto-Reconnect alle N Sekunden (Standard: 30)",
                ): vol.All(int, vol.Range(min=5, max=300)),
                vol.Optional(
                    CONF_PROFILE_INTERVAL,
                    default=DEFAULT_PROFILE_INTERVAL,
                    description="Profil-Anzeige alle N Sekunden aktualisieren (0 = aus, Standard: 60)",
                ): vol.All(int, vol.Range(min=0, max=MAX_PROFILE_INTERVAL)),
                vol.Optional(
                    CONF_PROFILES_JSON,
                    default="",
                    description="Optionale Profile als JSON, z. B. [{\"name\":\"System\",\"bars\":[...]}]",
                ): str,
                vol.Optional(
                    CONF_REMOTE_URL,
                    default="",
                    description="Optional: HTTP-Adresse der BLE-Brücke (Remote-Betrieb)",
                ): str,
            }

        return self.async_show_form(
            step_id="user",
            data_schema=vol.Schema(schema),
            errors=errors,
        )
