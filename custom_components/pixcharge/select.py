"""Select-Entities: Bilder und Profile als Dropdown-Menü."""

from __future__ import annotations

from bleak.exc import BleakError
from homeassistant.components.select import SelectEntity
from homeassistant.config_entries import ConfigEntry
from homeassistant.core import HomeAssistant
from homeassistant.exceptions import HomeAssistantError
from homeassistant.helpers.entity_platform import AddEntitiesCallback

from .ble import ImageStore, PixChargeDevice
from .const import DOMAIN
from .profiles import ProfileStore


class PixChargeImageSelect(SelectEntity):
    """Dropdown der gespeicherten Bilder; Auswahl zeigt das Bild auf der Matrix."""

    _attr_has_entity_name = True

    def __init__(self, device: PixChargeDevice, entry: ConfigEntry, images: ImageStore) -> None:
        self._device = device
        self._images = images
        self._attr_unique_id = f"{entry.entry_id}-images"
        self._attr_name = "Bild"
        self._attr_options = images.names

    @property
    def options(self) -> list[str]:
        return self._images.names

    @property
    def available(self) -> bool:
        return self._device.is_connected()

    async def async_select_option(self, option: str) -> None:
        try:
            await self._device.show_saved_image(option)
        except BleakError as err:
            raise HomeAssistantError(f"Gerät nicht erreichbar: {err}") from err
        except OSError as err:
            raise HomeAssistantError(f"Bild '{option}' nicht gefunden: {err}") from err
        self._attr_current_option = option


class PixChargePaintingSelect(SelectEntity):
    """Dropdown der gespeicherten Gemälde; Auswahl zeigt das Gemälde auf der Matrix."""

    _attr_has_entity_name = True

    def __init__(
        self, device: PixChargeDevice, entry: ConfigEntry, paintings: ImageStore
    ) -> None:
        self._device = device
        self._paintings = paintings
        self._attr_unique_id = f"{entry.entry_id}-paintings"
        self._attr_name = "Gemälde"
        self._attr_options = paintings.names
        # Wie beim Profil-Dropdown: Auswahl funktioniert auch, wenn das Gerät
        # gerade offline ist – show_painting verbindet sich dann automatisch.
        self._attr_available = True

    @property
    def options(self) -> list[str]:
        return self._paintings.names

    async def async_select_option(self, option: str) -> None:
        try:
            await self._device.show_painting(option)
        except BleakError as err:
            raise HomeAssistantError(f"Gerät nicht erreichbar: {err}") from err
        except OSError as err:
            raise HomeAssistantError(f"Gemälde '{option}' nicht gefunden: {err}") from err
        self._attr_current_option = option


class PixChargeProfileSelect(SelectEntity):
    """Dropdown für Profile, z. B. CPU/RAM als Balken."""

    _attr_has_entity_name = True

    def __init__(
        self,
        device: PixChargeDevice,
        entry: ConfigEntry,
        profiles: ProfileStore,
        hass: HomeAssistant,
        data: dict | None = None,
    ) -> None:
        self._device = device
        self._profiles = profiles
        self._hass = hass
        self._data = data
        self._attr_unique_id = f"{entry.entry_id}-profiles"
        self._attr_name = "Profil"
        self._attr_options = profiles.names()
        # Das Dropdown soll auch bedienbar sein, wenn das BLE-Gerät gerade offline ist;
        # show_profile versucht dann automatisch eine neue Verbindung.
        self._attr_available = True

    @property
    def options(self) -> list[str]:
        return self._profiles.names()

    async def async_select_option(self, option: str) -> None:
        bars = await self._hass.async_add_executor_job(self._profiles.get_bars, option)
        try:
            await self._device.show_profile(bars)
        except BleakError as err:
            raise HomeAssistantError(f"Gerät nicht erreichbar: {err}") from err
        self._attr_current_option = option
        if self._data is not None:
            self._data["current_profile"] = option


async def async_setup_entry(
    hass: HomeAssistant,
    entry: ConfigEntry,
    async_add_entities: AddEntitiesCallback,
) -> None:
    data = hass.data[DOMAIN][entry.entry_id]
    await data["images"].refresh()
    if data.get("paintings") is not None:
        await data["paintings"].refresh()

    entities = []

    image_entity = PixChargeImageSelect(data["device"], entry, data["images"])
    data["device"].register_entity(image_entity)
    entities.append(image_entity)

    paintings = data.get("paintings")
    if paintings is not None:
        painting_entity = PixChargePaintingSelect(data["device"], entry, paintings)
        data["device"].register_entity(painting_entity)
        entities.append(painting_entity)

    profiles = data.get("profiles")
    if profiles is not None:
        profile_entity = PixChargeProfileSelect(data["device"], entry, profiles, hass, data)
        data["device"].register_entity(profile_entity)
        entities.append(profile_entity)

    async_add_entities(entities)