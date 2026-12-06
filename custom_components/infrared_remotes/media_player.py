"""Expose native media controls for supported catalog appliances."""

import asyncio

from homeassistant.components.media_player import (
    MediaPlayerDeviceClass,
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


_AV_SWITCH = 30
_DEVICE_CLASSES = {
    **dict.fromkeys((1, 15, 37, 38, 48), MediaPlayerDeviceClass.TV),
    5: MediaPlayerDeviceClass.RECEIVER,
    7: MediaPlayerDeviceClass.PROJECTOR,
    **dict.fromkeys((2, 3, 4, 6, 11, 12, 14, 16, 18, 19, 20, 21, 22, 23, 25,
                     28, 29, _AV_SWITCH, 32, 33, 34, 35, 36, 47)),
}
# Harmony's amplifier category also contains soundbars and stereo systems.
_VERIFIED_DEVICE_CLASSES = {265203: MediaPlayerDeviceClass.SPEAKER}  # Samsung HW-H7500


async def async_setup_entry(
    hass: HomeAssistant, entry: ConfigEntry, add_entities: AddEntitiesCallback,
) -> None:
    for subentry in entry.get_subentries_of_type(APPLIANCE):
        device = subentry.data[CONF_PROFILE]["device"]
        device_type = (device.get("metadata") or {}).get("deviceType")
        if type(device_type) is not int or device_type not in _DEVICE_CLASSES:
            continue
        player = ApplianceMediaPlayer(subentry, device_type)
        if player.supported_features:
            add_entities([player], config_subentry_id=subentry.subentry_id)


class ApplianceMediaPlayer(ApplianceEntity, MediaPlayerEntity):
    """Expose the supported controls without guessing discrete power or mute."""

    _attr_name = None
    _attr_assumed_state = True
    _attr_state = None

    def __init__(self, subentry: ConfigSubentry, device_type: int) -> None:
        super().__init__(subentry)
        self._attr_unique_id = f"{subentry.subentry_id}:media_player"
        self._attr_device_class = _VERIFIED_DEVICE_CLASSES.get(
            self.device["id"], _DEVICE_CLASSES[device_type],
        )
        self._attr_supported_features = MediaPlayerEntityFeature(0)
        if device_type != _AV_SWITCH:
            if {"VolumeUp", "VolumeDown"} <= self.commands.keys():
                self._attr_supported_features |= MediaPlayerEntityFeature.VOLUME_STEP
            if "Play" in self.commands:
                self._attr_supported_features |= MediaPlayerEntityFeature.PLAY
            if "Pause" in self.commands:
                self._attr_supported_features |= MediaPlayerEntityFeature.PAUSE
            if "Stop" in self.commands:
                self._attr_supported_features |= MediaPlayerEntityFeature.STOP
        if self.device_class == MediaPlayerDeviceClass.TV and self._has_distinct_channel_commands():
            self._attr_supported_features |= (
                MediaPlayerEntityFeature.NEXT_TRACK | MediaPlayerEntityFeature.PREVIOUS_TRACK
            )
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
        discrete_power = device_type != _AV_SWITCH and power.get("type") == "discrete"
        self._on = self._sequence(power.get("on")) if discrete_power else None
        self._off = self._sequence(power.get("off")) if discrete_power else None
        if self._on:
            self._attr_supported_features |= MediaPlayerEntityFeature.TURN_ON
        if self._off:
            self._attr_supported_features |= MediaPlayerEntityFeature.TURN_OFF
        delay_ms = (metadata.get("timing") or {}).get("interKeyDelay")
        self._delay = delay_ms / 1000 if isinstance(delay_ms, int) and 0 <= delay_ms <= 5000 else 0.4

    def _has_distinct_channel_commands(self) -> bool:
        if not {"ChannelUp", "ChannelDown"} <= self.commands.keys():
            return False
        try:
            up = ProfileCommand(self.commands["ChannelUp"])
            down = ProfileCommand(self.commands["ChannelDown"])
        except ValueError:
            return False
        return (up.modulation, up.get_raw_timings()) != (down.modulation, down.get_raw_timings())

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

    async def async_media_play(self) -> None:
        await self._send_sequence(("Play",))

    async def async_media_pause(self) -> None:
        await self._send_sequence(("Pause",))

    async def async_media_stop(self) -> None:
        await self._send_sequence(("Stop",))

    async def async_media_next_track(self) -> None:
        await self._send_sequence(("ChannelUp",))

    async def async_media_previous_track(self) -> None:
        await self._send_sequence(("ChannelDown",))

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
