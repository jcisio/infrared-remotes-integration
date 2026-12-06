"""Shared device information for saved appliance controls."""

from homeassistant.components.infrared import InfraredEmitterConsumerEntity
from homeassistant.config_entries import ConfigSubentry
from homeassistant.helpers.device_registry import DeviceInfo

from .const import CONF_EMITTER, CONF_PROFILE, DOMAIN


class ApplianceEntity(InfraredEmitterConsumerEntity):
    """Send via a native emitter without consulting the catalog server."""

    _attr_has_entity_name = True
    _attr_should_poll = False

    def __init__(self, subentry: ConfigSubentry) -> None:
        self._infrared_emitter_entity_id = subentry.data[CONF_EMITTER]
        self.device = subentry.data[CONF_PROFILE]["device"]
        self.commands = {command["name"]: command["pronto"] for command in self.device["commands"]}
        self._attr_device_info = DeviceInfo(
            identifiers={(DOMAIN, subentry.subentry_id)},
            manufacturer=self.device["brand"],
            model=self.device["model"],
            name=subentry.title,
        )
