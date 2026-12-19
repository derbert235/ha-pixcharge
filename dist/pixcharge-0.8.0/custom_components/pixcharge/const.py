"""Konstanten der PixCharge-Integration."""

DOMAIN = "pixcharge"

CONF_ADDRESS = "address"
CONF_WIDTH = "width"
CONF_HEIGHT = "height"
CONF_REMOTE_URL = "bridge_url"
CONF_PIXEL_MAP = "pixel_map"
CONF_RECONNECT_INTERVAL = "reconnect_interval"
CONF_PROFILES = "profiles"
CONF_PROFILES_JSON = "profiles_json"
CONF_PROFILE_INTERVAL = "profile_interval"

DEFAULT_WIDTH = 16
DEFAULT_HEIGHT = 16
DEFAULT_RECONNECT_INTERVAL = 30
DEFAULT_PROFILE_INTERVAL = 60
DEFAULT_PROFILE = "System"
MIN_PROFILE_INTERVAL = 10
MAX_PROFILE_INTERVAL = 3600

# Ordner im HA-Konfigurationsverzeichnis für gespeicherte Bilder und Gemälde
IMAGES_DIR = "pixcharge_images"
PAINTINGS_DIR = "pixcharge_paintings"

# Koordinaten-Mapping des Panels.
# Live-Test am PC-15-1C (Hasen-Muster + Hälfentest, 18.11.2026): gesendete
# Pixel (X, Y) erscheinen direkt an (Spalte = X, Zeile = Y) – ohne Drehung.
PIXEL_MAP_NONE = "none"     # Standard: PC-15-1C (live verifiziert)
PIXEL_MAP_ROT90 = "rot90"   # Fallback für Geräte, die X/Y vertauschen
PIXEL_MAPS = (PIXEL_MAP_NONE, PIXEL_MAP_ROT90)


def device_coords(
    x: int,
    y: int,
    width: int,
    height: int,
    mapping: str = PIXEL_MAP_NONE,
) -> tuple[int, int]:
    """Bildkoordinaten (x = Spalte, y = Zeile) -> Koordinaten, die das Gerät versteht."""
    if mapping == PIXEL_MAP_NONE:
        return x, y
    return (height - 1 - y, x)

# iPIXEL-kompatibles BLE-Protokoll (ORICO PixCharge PC-15-1C)
SERVICE_UUID = "000000fa-0000-1000-8000-00805f9b34fb"
WRITE_CHAR_UUID = "0000fa02-0000-1000-8000-00805f9b34fb"
NOTIFY_CHAR_UUID = "0000fa03-0000-1000-8000-00805f9b34fb"

# Befehls-Opcodes (little-endian im Paket)
CMD_DATA_PNG = 0x0002
CMD_DATA_GIF = 0x0003
CMD_CLEAR = 0x0102
CMD_DIY = 0x0104
CMD_SET_PIXEL = 0x0105
CMD_CLOCK = 0x0106
CMD_POWER = 0x0107
CMD_DEFAULT = 0x8003
CMD_SET_TIME = 0x8001
CMD_BRIGHTNESS = 0x8004
CMD_UPSIDE_DOWN = 0x8006
CMD_SCREEN = 0x8007
CMD_FREEZE = 0x0003
CMD_FULLCOLOR = 0x0202

# Namen, mit denen PixCharge-/iDotMatrix-/iPIXEL-Geräte advertise
NAME_PREFIXES = ("led_ble", "pixcharge", "pc-15", "oricopix", "idot", "idm")
