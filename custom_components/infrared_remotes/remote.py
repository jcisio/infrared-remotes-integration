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
        layout = "generic"
        if self.device.get("id") == SAMSUNG_HW_H7500 or learned_type == "Soundbar / speaker":
            layout = "soundbar"
        elif learned_type == "TV" or device_type in TV_TYPES:
            layout = "tv"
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
