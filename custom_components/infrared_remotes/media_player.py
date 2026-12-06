"""Media controls for catalog appliances with volume step commands."""

import asyncio

from homeassistant.components.media_player import (
    MediaPlayerEntity,
    MediaPlayerEntityFeature,
    MediaPlayerState,
)
from homeassistant.config_entries import ConfigEntry, ConfigSubentry
from homeassistant.core import HomeAssistant
from homeassistant.exceptions import ServiceValidationError
from homeassistant.helpers.entity_platform import AddEntitiesCallback

from .const import APPLIANCE, CONF_PROFILE
from .entity import ApplianceEntity
from .signals import ProfileCommand


async def async_setup_entry(
    hass: HomeAssistant, entry: ConfigEntry, add_entities: AddEntitiesCallback,
) -> None:
    for subentry in entry.get_subentries_of_type(APPLIANCE):
        device = subentry.data[CONF_PROFILE]["device"]
        names = {command["name"] for command in device["commands"]}
        if {"VolumeUp", "VolumeDown"} <= names:
            add_entities([ApplianceMediaPlayer(subentry)], config_subentry_id=subentry.subentry_id)


class ApplianceMediaPlayer(ApplianceEntity, MediaPlayerEntity):
    """Expose the supported controls without guessing discrete power or mute."""

    _attr_name = None
    _attr_assumed_state = True
    _attr_state = None

    def __init__(self, subentry: ConfigSubentry) -> None:
        super().__init__(subentry)
        self._attr_unique_id = f"{subentry.subentry_id}:media_player"
        self._attr_supported_features = MediaPlayerEntityFeature.VOLUME_STEP
        metadata = self.device.get("metadata") or {}
        inputs = metadata.get("inputs") or {}
        self._sources = {}
        start = self._sequence(inputs["start"]) if inputs.get("start") else ()
        finish = self._sequence(inputs["finish"]) if inputs.get("finish") else ()
        if start is not None and finish is not None:
            for source in inputs.get("list", []):
                if commands := self._sequence(source.get("commands")):
                    self._sources[source["name"]] = start + commands + finish
        if self._sources:
            self._attr_source_list = list(self._sources)
            self._attr_supported_features |= MediaPlayerEntityFeature.SELECT_SOURCE

        power = metadata.get("power") or {}
        self._on = self._sequence(power.get("on")) if power.get("type") == "discrete" else None
        self._off = self._sequence(power.get("off")) if power.get("type") == "discrete" else None
        if self._on:
            self._attr_supported_features |= MediaPlayerEntityFeature.TURN_ON
        if self._off:
            self._attr_supported_features |= MediaPlayerEntityFeature.TURN_OFF
        delay_ms = (metadata.get("timing") or {}).get("interKeyDelay")
        self._delay = delay_ms / 1000 if isinstance(delay_ms, int) and 0 <= delay_ms <= 5000 else 0.4

    def _sequence(self, commands: object) -> tuple[str, ...] | None:
        if isinstance(commands, list) and commands and all(
            isinstance(command, str) and command in self.commands for command in commands
        ):
            return tuple(commands)
        return None

    async def _send_sequence(self, commands: tuple[str, ...]) -> None:
        for index, name in enumerate(commands):
            if index:
                await asyncio.sleep(self._delay)
            await self._send_command(ProfileCommand(self.commands[name]))

    async def async_volume_up(self) -> None:
        await self._send_sequence(("VolumeUp",))

    async def async_volume_down(self) -> None:
        await self._send_sequence(("VolumeDown",))

    async def async_turn_on(self) -> None:
        if self._on is None:
            raise ServiceValidationError("This profile has no discrete power-on command")
        await self._send_sequence(self._on)
        self._attr_state = MediaPlayerState.ON
        self.async_write_ha_state()

    async def async_turn_off(self) -> None:
        if self._off is None:
            raise ServiceValidationError("This profile has no discrete power-off command")
        await self._send_sequence(self._off)
        self._attr_state = MediaPlayerState.OFF
        self.async_write_ha_state()

    async def async_select_source(self, source: str) -> None:
        if source not in self._sources:
            raise ServiceValidationError("This profile has no direct command sequence for that source")
        await self._send_sequence(self._sources[source])
        self._attr_source = source
        self.async_write_ha_state()
