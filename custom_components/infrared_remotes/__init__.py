"""Set up stored Infrared remotes profiles."""

from pathlib import Path

from homeassistant.components import frontend
from homeassistant.components.http import StaticPathConfig
from homeassistant.config_entries import ConfigEntry
from homeassistant.const import Platform
from homeassistant.core import HomeAssistant
from homeassistant.helpers.typing import ConfigType
from homeassistant.setup import async_when_setup

PLATFORMS = [Platform.INFRARED, Platform.BUTTON, Platform.REMOTE, Platform.MEDIA_PLAYER]


async def async_setup(hass: HomeAssistant, config: ConfigType) -> bool:
    """Load the bundled dashboard card once, including after entry reloads."""
    async_when_setup(hass, "frontend", _register_card)
    return True


async def _register_card(hass: HomeAssistant, _domain: str) -> None:
    url = "/infrared_remotes/remote-card.js"
    path = Path(__file__).with_name("remote-card.js")
    await hass.http.async_register_static_paths([StaticPathConfig(url, str(path), False)])
    frontend.add_extra_js_url(hass, url)


async def async_setup_entry(hass: HomeAssistant, entry: ConfigEntry) -> None:
    await hass.config_entries.async_forward_entry_setups(entry, PLATFORMS)
    entry.async_on_unload(entry.add_update_listener(_reload_entry))


async def async_unload_entry(hass: HomeAssistant, entry: ConfigEntry) -> None:
    await hass.config_entries.async_unload_platforms_or_raise(entry, PLATFORMS)


async def _reload_entry(hass: HomeAssistant, entry: ConfigEntry) -> None:
    await hass.config_entries.async_reload(entry.entry_id)
