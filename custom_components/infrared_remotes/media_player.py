"""Expose native media controls for supported catalog appliances."""

import asyncio

from homeassistant.components.media_player import (
    MediaPlayerDeviceClass,
    MediaPlayerEntity,
    MediaPlayerEntityFeature,
    MediaPlayerState,
)
from homeassistant.config_entries import ConfigEntry, ConfigSubentry
from homeassistant.const import STATE_OFF, STATE_ON
from homeassistant.core import Event, EventStateChangedData, HomeAssistant, State, callback
from homeassistant.exceptions import ServiceValidationError
from homeassistant.helpers.entity_platform import AddEntitiesCallback
from homeassistant.helpers.event import async_track_state_change_event

from .const import APPLIANCE, CONF_POWER_SENSOR, CONF_PROFILE, SAMSUNG_HW_H7500, TV_TYPES
from .entity import ApplianceEntity
from .signals import ProfileCommand


_AV_SWITCH = 30
_POWER_FEEDBACK_TIMEOUT = 10
_POWER_STATES = {STATE_ON: MediaPlayerState.ON, STATE_OFF: MediaPlayerState.OFF}
_DEVICE_CLASSES = {
    **dict.fromkeys(TV_TYPES, MediaPlayerDeviceClass.TV),
    5: MediaPlayerDeviceClass.RECEIVER,
    7: MediaPlayerDeviceClass.PROJECTOR,
    **dict.fromkeys((2, 3, 4, 6, 11, 12, 14, 16, 18, 19, 20, 21, 22, 23, 25,
                     28, 29, _AV_SWITCH, 32, 33, 34, 35, 36, 47)),
}
# Harmony's amplifier category also contains soundbars and stereo systems.
_VERIFIED_DEVICE_CLASSES = {SAMSUNG_HW_H7500: MediaPlayerDeviceClass.SPEAKER}


async def async_setup_entry(
    hass: HomeAssistant, entry: ConfigEntry, add_entities: AddEntitiesCallback,
) -> None:
    for subentry in entry.get_subentries_of_type(APPLIANCE):
        device = subentry.data[CONF_PROFILE]["device"]
        device_type = (device.get("metadata") or {}).get("deviceType")
        if type(device_type) is not int or device_type not in _DEVICE_CLASSES:
            continue
        player = ApplianceMediaPlayer(subentry, device_type)
        if player.supported_features or subentry.data.get(CONF_POWER_SENSOR):
            add_entities([player], config_subentry_id=subentry.subentry_id)


class ApplianceMediaPlayer(ApplianceEntity, MediaPlayerEntity):
    """Expose the supported controls without guessing discrete power or mute."""

    _attr_name = None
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
        self._power_sensor = subentry.data.get(CONF_POWER_SENSOR)
        self._attr_assumed_state = not self._power_sensor
        discrete_power = device_type != _AV_SWITCH and power.get("type") == "discrete"
        self._on = self._sequence(power.get("on")) if discrete_power else None
        self._off = self._sequence(power.get("off")) if discrete_power else None
        self._toggle = (
            self._sequence(power.get("toggle"))
            if self._power_sensor and power.get("type") == "toggle" else None
        )
        self._toggle_lock = asyncio.Lock()
        self._pending_power: tuple[MediaPlayerState, float] | None = None
        if self._on or self._toggle:
            self._attr_supported_features |= MediaPlayerEntityFeature.TURN_ON
        if self._off or self._toggle:
            self._attr_supported_features |= MediaPlayerEntityFeature.TURN_OFF
        delay_ms = (metadata.get("timing") or {}).get("interKeyDelay")
        self._delay = delay_ms / 1000 if isinstance(delay_ms, int) and 0 <= delay_ms <= 5000 else 0.4

    async def async_added_to_hass(self) -> None:
        await super().async_added_to_hass()
        if self._power_sensor:
            self.async_on_remove(async_track_state_change_event(
                self.hass, self._power_sensor, self._async_power_sensor_changed,
            ))
            self._attr_state = self._power_state(self.hass.states.get(self._power_sensor))

    @staticmethod
    def _power_state(state: State | None) -> MediaPlayerState | None:
        return _POWER_STATES.get(state.state) if state else None

    @callback
    def _async_power_sensor_changed(self, event: Event[EventStateChangedData]) -> None:
        self._attr_state = self._power_state(event.data["new_state"])
        if self._pending_power and self._attr_state == self._pending_power[0]:
            self._pending_power = None
        self.async_write_ha_state()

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
        await self._async_set_power(MediaPlayerState.ON, self._on)

    async def async_turn_off(self) -> None:
        await self._async_set_power(MediaPlayerState.OFF, self._off)

    async def _async_set_power(
        self, target: MediaPlayerState, commands: tuple[str, ...] | None,
    ) -> None:
        if commands is not None:
            await self._send_sequence(commands)
            if not self._power_sensor:
                self._attr_state = target
                self.async_write_ha_state()
            return

        if self._toggle is None or self._power_sensor is None:
            raise ServiceValidationError(f"This profile has no discrete power-{target} command")
        if self._toggle_lock.locked():
            return

        async with self._toggle_lock:
            current = self._power_state(self.hass.states.get(self._power_sensor))
            if current is None or current == target:
                return
            loop = asyncio.get_running_loop()
            if self._pending_power and loop.time() < self._pending_power[1]:
                return

            try:
                await self._send_sequence(self._toggle)
            finally:
                # Part of the sequence may have been sent even if sending failed.
                if self._power_state(self.hass.states.get(self._power_sensor)) != target:
                    self._pending_power = (target, loop.time() + _POWER_FEEDBACK_TIMEOUT)

    async def async_select_source(self, source: str) -> None:
        if source not in self._sources:
            raise ServiceValidationError("This profile has no direct command sequence for that source")
        await self._send_sequence(self._sources[source])
        self._attr_source = source
        self.async_write_ha_state()
