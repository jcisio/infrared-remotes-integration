"""Expose named commands from saved profiles to remote.send_command."""

import asyncio
from collections.abc import Iterable
from typing import Any

from homeassistant.components.remote import (
    ATTR_DELAY_SECS,
    ATTR_NUM_REPEATS,
    DEFAULT_DELAY_SECS,
    RemoteEntity,
)
from homeassistant.config_entries import ConfigEntry, ConfigSubentry
from homeassistant.core import HomeAssistant
from homeassistant.exceptions import HomeAssistantError
from homeassistant.helpers.entity_platform import AddEntitiesCallback

from .const import APPLIANCE, CONF_PROFILE, SAMSUNG_HW_H7500, TV_TYPES
from .entity import ApplianceEntity
from .signals import ProfileCommand


_MODEL_LAYOUTS = {SAMSUNG_HW_H7500: "soundbar", 274182: "apple_tv"}  # Apple TV 2nd/3rd gen
_TYPE_LAYOUTS = {
    **dict.fromkeys(TV_TYPES, "tv"),
    **dict.fromkeys((12, 14, 16, 18), "set_top_box"),
    **dict.fromkeys((2, 3, 4, 25, 34, 47), "media_player"),
    5: "receiver",
    7: "projector",
    24: "light",
    45: "climate",
}
_LEARNED_LAYOUTS = {
    "TV": "tv",
    "Set-top box": "set_top_box",
    "Soundbar / speaker": "soundbar",
    "AV receiver": "receiver",
    "Media player": "media_player",
    "Projector": "projector",
    "Light": "light",
    "Climate / air conditioner": "climate",
    "Fan": "fan",
    "Blinds / curtains": "blinds",
}


async def async_setup_entry(
    hass: HomeAssistant, entry: ConfigEntry, add_entities: AddEntitiesCallback,
) -> None:
    for subentry in entry.get_subentries_of_type(APPLIANCE):
        add_entities([ApplianceRemote(subentry)], config_subentry_id=subentry.subentry_id)


class ApplianceRemote(ApplianceEntity, RemoteEntity):
    """Send stored commands without contacting the catalog."""

    _attr_name = None

    def __init__(self, subentry: ConfigSubentry) -> None:
        super().__init__(subentry)
        self._attr_unique_id = f"{subentry.subentry_id}:remote"
        self._attr_is_on = None
        learned_type = subentry.data[CONF_PROFILE].get("learned_type")
        device_type = (self.device.get("metadata") or {}).get("deviceType")
        layout = (
            _MODEL_LAYOUTS.get(self.device.get("id"))
            or _LEARNED_LAYOUTS.get(learned_type)
            or _TYPE_LAYOUTS.get(device_type, "generic")
        )
        self._attr_extra_state_attributes = {
            "commands": list(self.commands),
            "remote_layout": layout,
        }

    async def async_send_command(self, command: Iterable[str], **kwargs: Any) -> None:
        names = list(command)
        if missing := [name for name in names if name not in self.commands]:
            raise HomeAssistantError(f"Unknown infrared command: {missing[0]}")

        signals = [
            ProfileCommand(self.commands[name])
            for name in names
        ] * kwargs.get(ATTR_NUM_REPEATS, 1)
        delay = kwargs.get(ATTR_DELAY_SECS, DEFAULT_DELAY_SECS)
        for index, signal in enumerate(signals):
            if index:
                await asyncio.sleep(delay)
            await self._send_command(signal)
