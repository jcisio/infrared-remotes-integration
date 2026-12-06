"""Expose named commands from the saved profile as buttons."""

from homeassistant.components.button import ButtonEntity
from homeassistant.config_entries import ConfigEntry, ConfigSubentry
from homeassistant.core import HomeAssistant
from homeassistant.helpers.entity_platform import AddEntitiesCallback

from .const import APPLIANCE, CONF_PROFILE
from .entity import ApplianceEntity
from .signals import ProfileCommand


async def async_setup_entry(
    hass: HomeAssistant, entry: ConfigEntry, add_entities: AddEntitiesCallback,
) -> None:
    for subentry in entry.get_subentries_of_type(APPLIANCE):
        commands = subentry.data[CONF_PROFILE]["device"]["commands"]
        names = dict.fromkeys(command["name"] for command in commands)
        add_entities(
            [CommandButton(subentry, name) for name in names],
            config_subentry_id=subentry.subentry_id,
        )


class CommandButton(ApplianceEntity, ButtonEntity):
    """Send a single command."""

    def __init__(self, subentry: ConfigSubentry, command: str) -> None:
        super().__init__(subentry)
        self._attr_unique_id = f"{subentry.subentry_id}:button:{command}"
        self._attr_name = command
        self._command = command

    async def async_press(self) -> None:
        await self._send_command(ProfileCommand(self.commands[self._command]))
