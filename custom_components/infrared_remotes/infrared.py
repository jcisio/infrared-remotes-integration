"""Expose configured Tasmota bridges through the Home Assistant IR platform."""

from __future__ import annotations

from typing import TYPE_CHECKING

if TYPE_CHECKING:
    from homeassistant.components import mqtt
from homeassistant.components.infrared import (
    InfraredCommand,
    InfraredEmitterEntity,
    InfraredReceivedSignal,
    InfraredReceiverEntity,
)
from homeassistant.config_entries import ConfigEntry, ConfigSubentry
from homeassistant.core import HomeAssistant, callback
from homeassistant.exceptions import HomeAssistantError
from homeassistant.helpers.device_registry import DeviceInfo
from homeassistant.helpers.entity import Entity
from homeassistant.helpers.entity_platform import AddEntitiesCallback

from .const import BRIDGE, CONF_MQTT_TOPIC, CONF_RECEIVER, DOMAIN
from .tasmota import decode_result, encode_irsend


async def async_setup_entry(
    hass: HomeAssistant, entry: ConfigEntry, add_entities: AddEntitiesCallback,
) -> None:
    for bridge in entry.get_subentries_of_type(BRIDGE):
        entities = [TasmotaEmitter(bridge)]
        if bridge.data[CONF_RECEIVER]:
            entities.append(TasmotaReceiver(bridge))
        add_entities(entities, config_subentry_id=bridge.subentry_id)


class TasmotaBridgeEntity(Entity):
    """Track bridge availability using Tasmota's MQTT last will."""

    _attr_has_entity_name = True
    _attr_available = False

    def __init__(self, bridge: ConfigSubentry) -> None:
        self.topic = bridge.data[CONF_MQTT_TOPIC]
        self._attr_device_info = DeviceInfo(
            identifiers={(DOMAIN, bridge.subentry_id)}, manufacturer="Tasmota", name=bridge.title,
        )

    async def async_added_to_hass(self) -> None:
        await super().async_added_to_hass()
        if not self.hass.config_entries.async_has_entries(
            "mqtt", include_disabled=False, include_ignore=False,
        ):
            return

        from homeassistant.components import mqtt

        if not await mqtt.async_wait_for_mqtt_client(self.hass):
            return
        self.async_on_remove(mqtt.async_subscribe_connection_status(self.hass, self._connection_status))
        self.async_on_remove(await mqtt.async_subscribe(
            self.hass, f"tele/{self.topic}/LWT", self._lwt_received,
        ))
        await self._subscribe_receiver()

    async def _subscribe_receiver(self) -> None:
        """Subscribe to capture messages on a receiver."""

    @callback
    def _connection_status(self, connected: bool) -> None:
        if not connected and self._attr_available:
            self._attr_available = False
            self.async_write_ha_state()

    @callback
    def _lwt_received(self, message: mqtt.ReceiveMessage) -> None:
        if message.payload not in {"Online", "Offline"}:
            return
        self._attr_available = message.payload == "Online"
        self.async_write_ha_state()


class TasmotaEmitter(TasmotaBridgeEntity, InfraredEmitterEntity):
    """Send commands over MQTT without retaining them."""

    _attr_name = "Emitter"

    def __init__(self, bridge: ConfigSubentry) -> None:
        super().__init__(bridge)
        self._attr_unique_id = f"{bridge.subentry_id}:emitter"

    async def async_send_command(self, command: InfraredCommand) -> None:
        if not self.available:
            raise HomeAssistantError("Tasmota infrared bridge is offline")
        if command.repeat_count:
            raise HomeAssistantError("Raw Tasmota repeat bursts are not supported")
        try:
            payload = encode_irsend(command.get_raw_timings(), command.modulation)
        except ValueError as err:
            raise HomeAssistantError("Cannot encode this signal for Tasmota") from err
        from homeassistant.components import mqtt

        await mqtt.async_publish(self.hass, f"cmnd/{self.topic}/irsend", payload, retain=False)


class TasmotaReceiver(TasmotaBridgeEntity, InfraredReceiverEntity):
    """Forward live raw captures to native infrared consumers."""

    _attr_name = "Receiver"

    def __init__(self, bridge: ConfigSubentry) -> None:
        super().__init__(bridge)
        self._attr_unique_id = f"{bridge.subentry_id}:receiver"

    async def _subscribe_receiver(self) -> None:
        from homeassistant.components import mqtt

        self.async_on_remove(await mqtt.async_subscribe(
            self.hass, f"tele/{self.topic}/RESULT", self._result_received,
        ))

    @callback
    def _result_received(self, message: mqtt.ReceiveMessage) -> None:
        if not self.available or message.retain or not isinstance(message.payload, str):
            return
        if timings := decode_result(message.payload):
            self._handle_received_signal(InfraredReceivedSignal(timings=timings))
