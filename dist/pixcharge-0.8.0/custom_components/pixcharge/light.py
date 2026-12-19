"""Light-Entity: Haupt-Display des PixCharge (An/Aus, Helligkeit, Ganzflächencolor)."""

from __future__ import annotations

from homeassistant.components.light import (
    ATTR_BRIGHTNESS,
    ATTR_RGB_COLOR,
    ColorMode,
    LightEntity,
)
from homeassistant.config_entries import ConfigEntry
from homeassistant.core import HomeAssistant
from homeassistant.helpers.entity_platform import AddEntitiesCallback

from .ble import ImageStore, PixChargeDevice
from .const import DOMAIN


class PixChargeDisplayLight(LightEntity):
    """Das Pixel-Display als Licht: An/Aus, Helligkeits-Schieberegler, RGB-Füllfarbe."""

    _attr_has_entity_name = True

    def __init__(
        self,
        device: PixChargeDevice,
        entry: ConfigEntry,
        images: ImageStore,
        profiles=None,
        data: dict | None = None,
    ) -> None:
        self._device = device
        self._images = images
        self._profiles = profiles
        self._data = data or {}
        self._paintings = self._data.get("paintings")
        self._attr_unique_id = f"{entry.entry_id}-display"
        self._attr_name = "Display"
        self._attr_color_mode = ColorMode.RGB
        self._attr_supported_color_modes = {ColorMode.RGB}

    @property
    def available(self) -> bool:
        return self._device.is_connected()

    @property
    def is_on(self) -> bool:
        return self._device.on

    @property
    def brightness(self) -> int:
        # Gerät: 1-100, Home Assistant: 0-255
        return round(self._device.brightness * 255 / 100)

    async def async_turn_on(self, **kwargs) -> None:
        brightness = kwargs.get(ATTR_BRIGHTNESS)
        if brightness is not None:
            await self._device.set_brightness(max(1, min(100, round(brightness * 100 / 255))))
        rgb = kwargs.get(ATTR_RGB_COLOR)
        if rgb is not None:
            await self._device.fill(tuple(rgb))
        await self._device.set_power(True)

    async def async_turn_off(self, **kwargs) -> None:
        await self._device.set_power(False)

    @property
    def extra_state_attributes(self) -> dict:
        paintings = self._paintings or self._device.paintings
        return {
            "matrix": self._device.matrix_hex(),
            "width": self._device.width,
            "height": self._device.height,
            "device_brightness": self._device.brightness,
            "pixel_map": self._device.pixel_map,
            "images": self._images.list_names(),
            "paintings": paintings.list_names() if paintings is not None else [],
            "profiles": self._profiles.names() if self._profiles is not None else [],
            "profile_interval": int(self._data.get("profile_interval", 0) or 0),
            "current_profile": self._data.get("current_profile"),
            "address": self._device.address,
        }

    # Ältere HA-Versionen kennen statt extra_state_attributes extra_attributes
    extra_attributes = extra_state_attributes


async def async_setup_entry(
    hass: HomeAssistant,
    entry: ConfigEntry,
    async_add_entities: AddEntitiesCallback,
) -> None:
    data = hass.data[DOMAIN][entry.entry_id]
    entity = PixChargeDisplayLight(
        data["device"], entry, data["images"], data.get("profiles"), data
    )
    data["device"].register_entity(entity)
    async_add_entities([entity])
