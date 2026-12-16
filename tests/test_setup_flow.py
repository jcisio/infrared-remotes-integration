"""Exercise the setup flow on a temporary Home Assistant Core instance."""

import asyncio
import json
import logging
from pathlib import Path
import tempfile
import unittest
import warnings
from types import SimpleNamespace
from unittest.mock import AsyncMock, patch

from aiohttp.web import NotAppKeyWarning
from homeassistant import auth, loader
from homeassistant.components import frontend, infrared, mqtt
from homeassistant.components.http.server import HomeAssistantHTTP
from homeassistant.components.media_player import MediaPlayerEntityFeature
from homeassistant.exceptions import HomeAssistantError
from homeassistant.config_entries import ConfigEntries, ConfigEntryState
from homeassistant.const import EVENT_COMPONENT_LOADED
from homeassistant.core import HomeAssistant
from homeassistant.data_entry_flow import FlowResultType
from homeassistant.helpers import device_registry, entity_registry, frame, restore_state
from infrared_protocols.commands.samsung36 import Samsung36Command

from custom_components.infrared_remotes import config_flow, media_player, signals
from custom_components.infrared_remotes.const import (
    APPLIANCE, BRIDGE, CONF_POWER_SENSOR, CONF_PROFILE, DOMAIN,
)

SIGNALS = json.loads((Path(__file__).parent / "fixtures/matching.json").read_text())
CATALOG = {"schema_version": 2, "archive_revision": "fixture-revision"}
SPEAKER = {"id": 1, "brand": "Fixture", "model": "Speaker"}
ALIAS = {"id": 2, "brand": "Fixture", "model": "Speaker alias"}
RECEIVER = {"id": 3, "brand": "Fixture", "model": "Receiver"}
PROFILE = {
    "catalog": CATALOG,
    "device": {
        **SPEAKER,
        "coverage": "playable",
        "metadata": {},
        "commands": [{"name": "VolumeDown", "pronto": "0000 006D 0001 0000 0010 0100"}],
    },
}


class TestSetupFlow(unittest.IsolatedAsyncioTestCase):
    async def asyncSetUp(self):
        self.temp = self.enterContext(tempfile.TemporaryDirectory())
        Path(self.temp, "custom_components").symlink_to(
            Path(__file__).resolve().parents[1] / "custom_components", target_is_directory=True,
        )
        self.hass = HomeAssistant(self.temp)
        self.enterContext(patch.object(HomeAssistantHTTP, "async_bind", new_callable=AsyncMock))
        # The fixture does not serve HTTP traffic.
        self.enterContext(patch("aiohttp_fast_zlib.enable"))
        loader_logger = logging.getLogger(loader.__name__)

        def show_unexpected_logs(record):
            return record.msg != loader.CUSTOM_WARNING or record.args != (DOMAIN,)

        loader_logger.addFilter(show_unexpected_logs)
        self.addCleanup(loader_logger.removeFilter, show_unexpected_logs)
        loader.async_setup(self.hass)
        frame.async_setup(self.hass)
        device_registry.async_setup(self.hass)
        self.hass.config.skip_pip = True
        self.hass.config_entries = ConfigEntries(self.hass, {})
        await self.hass.config_entries.async_initialize()
        await asyncio.gather(
            device_registry.async_load(self.hass, load_empty=True),
            entity_registry.async_load(self.hass, load_empty=True),
            restore_state.async_load(self.hass, load_empty=True),
        )
        self.hass.auth = await auth.auth_manager_from_config(self.hass, [], [])
        self.api = AsyncMock()
        self.api.metadata.return_value = CATALOG
        self.api.device_types.return_value = {"device_types": [{"id": 19, "label": "Soundbar"}]}
        self.api.profile.return_value = PROFILE
        self.enterContext(patch.object(config_flow, "async_get_clientsession"))
        self.client = self.enterContext(patch.object(config_flow, "CatalogClient", return_value=self.api))
        self.enterContext(patch.object(config_flow, "async_get_emitters", return_value=["infrared.fixture_tx"]))
        self.enterContext(patch.object(config_flow, "async_get_receivers", return_value=["infrared.fixture_rx"]))
        self.send = self.enterContext(patch.object(config_flow, "async_send_command", new_callable=AsyncMock))
        self._callbacks = []

        def subscribe(_hass, entity_id, receive):
            self.assertEqual(entity_id, "infrared.fixture_rx")
            self._callbacks.append(receive)
            return lambda: self._callbacks.remove(receive)

        self.enterContext(patch.object(signals, "async_subscribe_receiver", side_effect=subscribe))
        with warnings.catch_warnings():
            # Core also stores hass under a legacy string key for compatibility.
            warnings.filterwarnings(
                "ignore",
                message=r"It is recommended to use web\.AppKey instances for keys\.",
                category=NotAppKeyWarning,
                module=r"^homeassistant\.components\.http\.server$",
            )
            result = await self.hass.config_entries.flow.async_init(DOMAIN, context={"source": "user"})
        self.assertEqual(result["type"], FlowResultType.CREATE_ENTRY)
        self.entry = result["result"]
        self.assertEqual(self.entry.state, ConfigEntryState.LOADED)
        self.manager = self.hass.config_entries.subentries

    async def asyncTearDown(self):
        await self.hass.async_stop(force=True)

    async def _add(self, receiver=False, power_sensor=None):
        result = await self.manager.async_init(
            (self.entry.entry_id, APPLIANCE), context={"source": "user"},
        )
        self.flow_id = result["flow_id"]
        hardware = {"emitter": "infrared.fixture_tx"}
        if receiver:
            hardware["receiver"] = "infrared.fixture_rx"
        if power_sensor:
            hardware[CONF_POWER_SENSOR] = power_sensor
        return await self.manager.async_configure(self.flow_id, hardware)

    async def _choose(self, destination):
        return await self.manager.async_configure(self.flow_id, {"next_step_id": destination})

    async def _capture(self, fixture, command=None, action="capture"):
        progress = await self._choose(action)
        self.assertEqual(progress["type"], FlowResultType.SHOW_PROGRESS)
        if command is not None:
            self.assertEqual(progress["progress_action"], "listening_for_command")
            self.assertEqual(progress["description_placeholders"]["command"], command)
        else:
            self.assertEqual(progress["progress_action"], "listening")
        await asyncio.sleep(0)
        self.assertEqual(len(self._callbacks), 1)
        self.assertFalse(self._callbacks[0](signals.InfraredReceivedSignal(timings=SIGNALS["repeat_only"]["timings"])))
        self.assertTrue(self._callbacks[0](signals.InfraredReceivedSignal(timings=fixture["timings"])))
        await asyncio.sleep(0)
        return await self.manager.async_configure(self.flow_id)

    async def test_lookup_transmit_only_and_save(self):
        lookup = await self._add()
        self.assertEqual(lookup["step_id"], "lookup")
        self.api.search.return_value = {"devices": [{**SPEAKER, "coverage": "playable"}], "next_offset": None}
        result = await self.manager.async_configure(
            self.flow_id, {"brand": " Fixture ", "model": "Speaker", "device_type": "19"},
        )
        self.assertEqual(result["step_id"], "choose_profile")
        self.api.search.assert_awaited_once_with(brand="Fixture", model="Speaker", device_type=19, offset=0)
        await self.manager.async_configure(self.flow_id, {"device": "1"})
        result = await self._choose("save")
        self.assertEqual(result["type"], FlowResultType.CREATE_ENTRY)
        self.assertEqual(self.entry.get_subentries_of_type(APPLIANCE)[0].data[CONF_PROFILE], PROFILE)
        self.send.assert_not_awaited()
        await self.hass.async_block_till_done()
        self.assertEqual(self.entry.state, ConfigEntryState.LOADED)
        self.assertTrue(self.hass.states.async_entity_ids("remote"))
        self.assertTrue(self.hass.states.async_entity_ids("button"))

    async def test_public_setup_uses_no_credentials(self):
        self.assertEqual(self.entry.unique_id, config_flow.DEFAULT_URL)
        self.assertEqual(self.entry.data, {})
        self.client.assert_called_once_with(config_flow.async_get_clientsession.return_value)
        self.api.metadata.assert_awaited_once()

    async def test_dashboard_card_registered_with_frontend(self):
        modules = frontend.UrlManager(lambda *_: None, [])
        self.hass.data[frontend.DATA_EXTRA_MODULE_URL] = modules
        with patch.object(HomeAssistantHTTP, "start", new_callable=AsyncMock):
            self.hass.bus.async_fire(EVENT_COMPONENT_LOADED, {"component": "frontend"})
            await self.hass.async_block_till_done()
        url = "/infrared_remotes/remote-card.js"
        self.assertIn(url, modules.urls)
        self.assertIn(url, {route.resource.canonical for route in self.hass.http.app.router.routes()})

    async def test_native_media_mapping_and_generic_fallback(self):
        self.hass.states.async_set("infrared.fixture_tx", "unknown")
        feature = MediaPlayerEntityFeature
        volume = ("VolumeUp", "VolumeDown")
        cases = (
            (1, ("Play", "Pause", "Stop"), {}, "tv", feature.PLAY | feature.PAUSE | feature.STOP),
            (5, volume, {}, "receiver", feature.VOLUME_STEP),
            (7, ("PowerOn",), {"power": {"type": "discrete", "on": ["PowerOn"]}},
             "projector", feature.TURN_ON),
            (19, volume, {}, "speaker", feature.VOLUME_STEP),
            (19, volume, {}, None, feature.VOLUME_STEP),
            (4, ("Play",), {}, None, feature.PLAY),
            (30, ("InputHDMI1", "Play"), {"inputs": {"list": [
                {"name": "HDMI 1", "commands": ["InputHDMI1"]},
            ]}}, None, feature.SELECT_SOURCE),
            (30, volume, {}, None, 0),
            (12, ("PowerToggle",), {"power": {"type": "toggle", "toggle": ["PowerToggle"]}}, None, 0),
            (24, volume, {}, None, 0),
            (45, volume, {}, None, 0),
            (None, volume, {}, None, 0),
            (51, ("DirectionUp", "Menu"), {}, None, 0),
            (1, ("ChannelUp",), {}, None, 0),
            (1, ("ChannelUp", "ChannelDown"), {}, None, 0),
        )
        registry = entity_registry.async_get(self.hass)
        for index, (device_type, commands, metadata, device_class, features) in enumerate(cases):
            with self.subTest(device_type=device_type, commands=commands):
                device_id = 265203 if device_class == "speaker" else index + 10
                if device_type == 51:
                    device_id = 274182
                device = {**SPEAKER, "id": device_id, "model": f"Test {device_id}", "coverage": "playable"}
                pronto = PROFILE["device"]["commands"][0]["pronto"]
                self.api.search.return_value = {"devices": [device], "next_offset": None}
                self.api.profile.return_value = {**PROFILE, "device": {
                    **device,
                    "metadata": {**metadata, "deviceType": device_type},
                    "commands": [{"name": name, "pronto": pronto} for name in commands],
                }}
                await self._add()
                await self.manager.async_configure(self.flow_id, {"model": device["model"]})
                await self.manager.async_configure(self.flow_id, {"device": str(device_id)})
                result = await self._choose("save")
                self.assertEqual(result["type"], FlowResultType.CREATE_ENTRY)
                await self.hass.async_block_till_done()
                subentry = next(s for s in self.entry.get_subentries_of_type(APPLIANCE)
                                if s.data[CONF_PROFILE]["device"]["id"] == device_id)
                unique_id = subentry.subentry_id
                remote_id = registry.async_get_entity_id("remote", DOMAIN, f"{unique_id}:remote")
                remote = self.hass.states.get(remote_id)
                self.assertEqual(remote.attributes["commands"], list(commands))
                layout = {
                    1: "tv", 4: "media_player", 5: "receiver", 7: "projector", 12: "set_top_box",
                    24: "light", 45: "climate", 51: "apple_tv",
                }.get(device_type, "generic")
                if device_class == "speaker":
                    layout = "soundbar"
                self.assertEqual(remote.attributes["remote_layout"], layout)
                self.assertIsNotNone(registry.async_get_entity_id("button", DOMAIN, f"{unique_id}:button:{commands[0]}"))
                player_id = registry.async_get_entity_id("media_player", DOMAIN, f"{unique_id}:media_player")
                if features:
                    attributes = self.hass.states.get(player_id).attributes
                    self.assertEqual(attributes.get("device_class"), device_class)
                    self.assertEqual(attributes["supported_features"], features)
                else:
                    self.assertIsNone(player_id)

    async def test_toggle_only_player_uses_sensor_and_guards_power_commands(self):
        sensor = "binary_sensor.fixture_power"
        self.api.profile.return_value = {**PROFILE, "device": {
            **PROFILE["device"],
            "metadata": {"deviceType": 12, "power": {"type": "toggle", "toggle": ["PowerToggle"]}},
            "commands": [{"name": "PowerToggle", "pronto": PROFILE["device"]["commands"][0]["pronto"]}],
        }}
        self.api.search.return_value = {"devices": [{**SPEAKER, "coverage": "playable"}], "next_offset": None}
        self.hass.states.async_set("infrared.fixture_tx", "unknown")
        self.hass.states.async_set(sensor, "off")
        await self._add(power_sensor=sensor)
        await self.manager.async_configure(self.flow_id, {"model": "Speaker"})
        await self.manager.async_configure(self.flow_id, {"device": "1"})
        await self._choose("save")
        await self.hass.async_block_till_done()

        (player_id,) = self.hass.states.async_entity_ids("media_player")
        player = self.hass.states.get(player_id)
        self.assertEqual(player.state, "off")
        self.assertFalse(player.attributes.get("assumed_state", False))
        self.assertEqual(
            player.attributes["supported_features"],
            MediaPlayerEntityFeature.TURN_ON | MediaPlayerEntityFeature.TURN_OFF,
        )

        async def power(action):
            await self.hass.services.async_call("media_player", action, {"entity_id": player_id}, blocking=True)

        started = asyncio.Event()
        release = asyncio.Event()

        async def slow_send(*args, **kwargs):
            started.set()
            await release.wait()

        with patch.object(infrared.helpers, "async_send_command", new_callable=AsyncMock) as send:
            await power("turn_off")
            send.assert_not_awaited()
            send.side_effect = slow_send
            first = asyncio.create_task(power("turn_on"))
            try:
                await asyncio.wait_for(started.wait(), timeout=1)
                await asyncio.wait_for(power("turn_on"), timeout=1)
            finally:
                release.set()
                await first
            await power("turn_on")
            send.assert_awaited_once()
            self.assertEqual(self.hass.states.get(player_id).state, "off")

            self.hass.states.async_set(sensor, "on")
            await self.hass.async_block_till_done()
            self.assertEqual(self.hass.states.get(player_id).state, "on")
            await power("turn_off")
            self.assertEqual(send.await_count, 2)

            self.hass.states.async_set(sensor, "off")
            await self.hass.async_block_till_done()
            self.hass.states.async_remove(sensor)
            await self.hass.async_block_till_done()
            self.assertEqual(self.hass.states.get(player_id).state, "unknown")
            await power("turn_on")
            await power("turn_off")
            self.assertEqual(send.await_count, 2)

            self.hass.states.async_set(sensor, "off")
            await self.hass.async_block_till_done()
            with patch.object(media_player, "_POWER_FEEDBACK_TIMEOUT", 0):
                await power("turn_on")
            await power("turn_on")
            self.assertEqual(send.await_count, 4)

    async def test_reconfigure_power_feedback_preserves_profile_and_discrete_controls(self):
        sensor = "binary_sensor.fixture_power"
        self.api.profile.return_value = {**PROFILE, "device": {
            **PROFILE["device"],
            "metadata": {"deviceType": 1, "power": {"type": "discrete", "on": ["PowerOn"]}},
            "commands": [{"name": "PowerOn", "pronto": PROFILE["device"]["commands"][0]["pronto"]}],
        }}
        self.api.search.return_value = {"devices": [{**SPEAKER, "coverage": "playable"}], "next_offset": None}
        self.hass.states.async_set("infrared.fixture_tx", "unknown")
        self.hass.states.async_set(sensor, "off")
        await self._add()
        await self.manager.async_configure(self.flow_id, {"model": "Speaker"})
        await self.manager.async_configure(self.flow_id, {"device": "1"})
        await self._choose("save")
        await self.hass.async_block_till_done()
        (subentry,) = self.entry.get_subentries_of_type(APPLIANCE)
        original_data = dict(subentry.data)
        (player_id,) = self.hass.states.async_entity_ids("media_player")

        self.assertTrue(self.entry.supported_subentry_types[APPLIANCE]["supports_reconfigure"])

        async def reconfigure(data):
            form = await self.manager.async_init(
                (self.entry.entry_id, APPLIANCE),
                context={"source": "reconfigure", "subentry_id": subentry.subentry_id},
            )
            result = await self.manager.async_configure(form["flow_id"], data)
            self.assertEqual(result["reason"], "reconfigure_successful")
            await self.hass.async_block_till_done()

        await reconfigure({CONF_POWER_SENSOR: sensor})
        self.assertEqual(subentry.data, {**original_data, CONF_POWER_SENSOR: sensor})
        self.assertEqual(self.hass.states.get(player_id).state, "off")
        with patch.object(infrared.helpers, "async_send_command", new_callable=AsyncMock) as send:
            await self.hass.services.async_call("media_player", "turn_on", {"entity_id": player_id}, blocking=True)
            send.assert_awaited_once()
        self.assertEqual(self.hass.states.get(player_id).state, "off")
        self.hass.states.async_set(sensor, "on")
        await self.hass.async_block_till_done()
        self.assertEqual(self.hass.states.get(player_id).state, "on")

        await reconfigure({})
        self.assertEqual(subentry.data, original_data)
        self.assertEqual(self.hass.states.get(player_id).state, "unknown")
        with patch.object(infrared.helpers, "async_send_command", new_callable=AsyncMock) as send:
            await self.hass.services.async_call("media_player", "turn_on", {"entity_id": player_id}, blocking=True)
            send.assert_awaited_once()
        self.hass.states.async_set(sensor, "off")
        await self.hass.async_block_till_done()
        self.assertEqual(self.hass.states.get(player_id).state, "on")

    async def test_tv_channel_actions_and_mute_toggle(self):
        waveforms = {
            "ChannelUp": "0000 006D 0001 0000 0010 0100",
            "ChannelDown": "0000 006D 0001 0000 0020 0100",
            "Mute": "0000 006D 0001 0000 0030 0100",
        }
        self.api.profile.return_value = {**PROFILE, "device": {
            **PROFILE["device"],
            "metadata": {"deviceType": 1},
            "commands": [{"name": name, "pronto": pronto} for name, pronto in waveforms.items()],
        }}
        self.api.search.return_value = {
            "devices": [{**SPEAKER, "coverage": "playable"}], "next_offset": None,
        }
        self.hass.states.async_set("infrared.fixture_tx", "unknown")
        await self._add()
        await self.manager.async_configure(self.flow_id, {"model": "Speaker"})
        await self.manager.async_configure(self.flow_id, {"device": "1"})
        result = await self._choose("save")
        self.assertEqual(result["type"], FlowResultType.CREATE_ENTRY)
        await self.hass.async_block_till_done()

        (player_id,) = self.hass.states.async_entity_ids("media_player")
        features = self.hass.states.get(player_id).attributes["supported_features"]
        self.assertEqual(features, MediaPlayerEntityFeature.NEXT_TRACK | MediaPlayerEntityFeature.PREVIOUS_TRACK)
        registry = entity_registry.async_get(self.hass)
        (subentry,) = self.entry.get_subentries_of_type(APPLIANCE)
        mute_id = registry.async_get_entity_id("button", DOMAIN, f"{subentry.subentry_id}:button:Mute")
        with patch.object(infrared.helpers, "async_send_command", new_callable=AsyncMock) as send:
            await self.hass.services.async_call(
                "media_player", "media_next_track", {"entity_id": player_id}, blocking=True,
            )
            await self.hass.services.async_call(
                "media_player", "media_previous_track", {"entity_id": player_id}, blocking=True,
            )
            await self.hass.services.async_call("button", "press", {"entity_id": mute_id}, blocking=True)
            self.assertEqual(
                [call.args[2].get_raw_timings() for call in send.await_args_list],
                [[421], [841], [1262]],
            )

    async def test_lookup_requires_a_filter_and_keeps_it_across_pages(self):
        self.api.search.side_effect = [
            {"devices": [{**SPEAKER, "coverage": "metadata-only"}], "next_offset": 25},
            {"devices": [{**SPEAKER, "coverage": "playable"}], "next_offset": None},
        ]
        await self._add()
        result = await self.manager.async_configure(self.flow_id, {"brand": " "})
        self.assertEqual(result["errors"], {"base": "missing_filters"})
        self.api.search.assert_not_awaited()
        result = await self.manager.async_configure(self.flow_id, {"device_type": "19"})
        self.assertEqual(result["menu_options"], ["lookup_more", "lookup"])
        self.api.search.assert_awaited_once_with(brand=None, model=None, device_type=19, offset=0)
        result = await self._choose("lookup_more")
        self.assertEqual(result["step_id"], "choose_profile")
        self.api.search.assert_awaited_with(brand=None, model=None, device_type=19, offset=25)

    async def test_match_listens_immediately_and_allows_testing_before_save(self):
        self.api.match.side_effect = [
            {"catalog": CATALOG, "status": "ambiguous", "next_command": "Mute",
             "candidates": [{"models": [SPEAKER, ALIAS]}, {"models": [RECEIVER]}]},
            {"catalog": CATALOG, "status": "matched", "next_command": None,
             "candidates": [{"models": [SPEAKER, ALIAS]}]},
        ]
        await self._add(receiver=True)
        first = await self._capture(SIGNALS["initial"])
        self.assertIn("capture", first["menu_options"])
        self.assertIn("Mute", first["description_placeholders"]["result"])
        result = await self._capture(SIGNALS["followup"], command="Mute")
        self.assertIn("choose_profile", result["menu_options"])
        self.api.match.assert_awaited_with([SIGNALS["initial"], SIGNALS["followup"]])
        self.assertEqual(self._callbacks, [])
        await self._choose("choose_profile")
        await self.manager.async_configure(self.flow_id, {"device": "1"})
        self.assertEqual(self.entry.get_subentries_of_type(APPLIANCE), [])
        await self._choose("test_command")
        await self.manager.async_configure(self.flow_id, {"command": "VolumeDown"})
        self.send.assert_awaited_once()
        result = await self._choose("save")
        self.assertEqual(result["type"], FlowResultType.CREATE_ENTRY)
        self.assertEqual(len(self.entry.get_subentries_of_type(APPLIANCE)), 1)

    async def test_match_can_skip_suggestion_and_retry_without_losing_evidence(self):
        self.api.match.side_effect = [
            {"catalog": CATALOG, "status": "ambiguous", "next_command": "Mute",
             "candidates": [{"models": [SPEAKER, ALIAS]}, {"models": [RECEIVER]}]},
            {"catalog": CATALOG, "status": "no_match", "next_command": None, "candidates": []},
            {"catalog": CATALOG, "status": "matched", "next_command": None,
             "candidates": [{"models": [SPEAKER, ALIAS]}]},
        ]
        await self._add(receiver=True)
        result = await self._capture(SIGNALS["initial"])
        self.assertIn("capture_any", result["menu_options"])
        result = await self._capture(SIGNALS["unknown"], action="capture_any")
        self.api.match.assert_awaited_with([SIGNALS["initial"], SIGNALS["unknown"]])
        self.assertIn("capture", result["menu_options"])
        self.assertIn("capture_any", result["menu_options"])
        result = await self._capture(SIGNALS["followup"], command="Mute")
        self.assertIn("choose_profile", result["menu_options"])
        self.api.match.assert_awaited_with([SIGNALS["initial"], SIGNALS["followup"]])
        self.send.assert_not_awaited()

    async def test_match_sends_decoded_key_with_noisy_capture(self):
        self.api.match.return_value = {
            "catalog": CATALOG, "status": "ambiguous", "next_command": "Mute",
            "candidates": [{"models": [SPEAKER]}, {"models": [RECEIVER]}],
        }
        await self._add(receiver=True)
        raw = Samsung36Command(address=0x0CF0, command=0x01EE1).get_raw_timings()[:-1]
        noisy = [
            (abs(timing) + (index % 5 - 2) * 30) * (1 if index % 2 == 0 else -1)
            for index, timing in enumerate(raw)
        ]
        await self._capture({"timings": noisy})
        self.api.match.assert_awaited_once_with([{
            "timings": noisy,
            "decoded": {"protocol": "samsung36", "address": 0x0CF0, "code": 0x01EE1},
        }])

    async def test_match_can_finish_on_fourth_capture(self):
        ambiguous = {
            "catalog": CATALOG, "status": "ambiguous", "next_command": None,
            "candidates": [{"models": [SPEAKER, ALIAS]}, {"models": [RECEIVER]}],
        }
        self.api.match.side_effect = [
            ambiguous, ambiguous, ambiguous,
            {"catalog": CATALOG, "status": "matched", "next_command": None,
             "candidates": [{"models": [SPEAKER, ALIAS]}]},
        ]
        await self._add(receiver=True)
        for _ in range(4):
            result = await self._capture(SIGNALS["initial"])
        self.assertIn("choose_profile", result["menu_options"])
        self.assertNotIn("capture", result["menu_options"])
        self.api.match.assert_awaited_with([SIGNALS["initial"]] * 4)

    async def _learn(self, button, timings, modulation=None):
        await self._choose("learn_button")
        progress = await self.manager.async_configure(self.flow_id, button)
        self.assertEqual(progress["type"], FlowResultType.SHOW_PROGRESS)
        await asyncio.sleep(0)
        self.assertTrue(self._callbacks[0](
            signals.InfraredReceivedSignal(timings=timings, modulation=modulation),
        ))
        await asyncio.sleep(0)
        result = await self.manager.async_configure(self.flow_id)
        self.assertEqual(result["step_id"], "learn_commands")
        self.assertEqual(self._callbacks, [])

    async def test_learned_remote_layouts(self):
        self.hass.states.async_set("infrared.fixture_tx", "unknown")
        for device_type, button, layout in (
            ("Fan", "Oscillate", "fan"),
            ("Blinds / curtains", "Open", "blinds"),
            ("Climate / air conditioner", "Cool 24°C", "climate"),
            ("Other", "Power", "generic"),
        ):
            with self.subTest(device_type=device_type):
                await self._add(receiver=True)
                await self._choose("learn_device")
                await self.manager.async_configure(self.flow_id, {
                    "name": device_type, "device_type": device_type,
                })
                await self._learn({"button": button}, SIGNALS["initial"]["timings"])
                await self._choose("save")
                await self.hass.async_block_till_done()
                remote = next(state for state in self.hass.states.async_all("remote")
                              if state.attributes["commands"] == [button])
                self.assertEqual(remote.attributes["remote_layout"], layout)

    async def test_learn_test_save_and_reconfigure_local_commands(self):
        self.client.reset_mock()
        setup = await self._add(receiver=True)
        self.assertIn("learn_device", setup["menu_options"])
        await self._choose("learn_device")
        menu = await self.manager.async_configure(self.flow_id, {
            "name": "Office TV", "device_type": "TV",
        })
        self.assertNotIn("save", menu["menu_options"])
        first = SIGNALS["initial"]["timings"]
        second = SIGNALS["followup"]["timings"]
        await self._learn({"button": "Volume up"}, first, modulation=40_000)
        await self._choose("test_command")
        menu = await self.manager.async_configure(self.flow_id, {"command": "Volume up"})
        self.assertEqual(menu["step_id"], "learn_commands")
        emitter, command = self.send.await_args.args[1:]
        self.assertEqual(emitter, "infrared.fixture_tx")
        self.assertAlmostEqual(command.modulation, 40_000, delta=200)
        for expected, actual in zip(first, command.get_raw_timings(), strict=True):
            self.assertAlmostEqual(expected, actual, delta=14)
        self.assertFalse(self.entry.get_subentries_of_type(APPLIANCE))

        await self._choose("save")
        await self.hass.async_block_till_done()
        (subentry,) = self.entry.get_subentries_of_type(APPLIANCE)
        (remote_id,) = self.hass.states.async_entity_ids("remote")
        (button_id,) = self.hass.states.async_entity_ids("button")
        saved = subentry.data[CONF_PROFILE]

        form = await self.manager.async_init(
            (self.entry.entry_id, APPLIANCE),
            context={"source": "reconfigure", "subentry_id": subentry.subentry_id},
        )
        self.flow_id = form["flow_id"]
        self.assertEqual(form["step_id"], "learn_receiver")
        await self.manager.async_configure(self.flow_id, {"receiver": "infrared.fixture_rx"})
        await self._learn({"custom_button": "HDMI 1"}, first)
        await self._learn({"button": "Volume up"}, second)
        self.assertEqual(subentry.data[CONF_PROFILE], saved)
        self.assertEqual((await self._choose("save"))["reason"], "reconfigure_successful")
        await self.hass.async_block_till_done()

        self.assertEqual(self.hass.states.async_entity_ids("remote"), [remote_id])
        self.hass.states.async_set("infrared.fixture_tx", "unknown")
        await self.hass.async_block_till_done()
        attributes = self.hass.states.get(remote_id).attributes
        self.assertEqual(attributes["remote_layout"], "tv")
        self.assertEqual(attributes["commands"], ["Volume up", "HDMI 1"])
        self.assertIn(button_id, self.hass.states.async_entity_ids("button"))
        self.assertEqual(len(self.hass.states.async_entity_ids("button")), 2)
        with patch.object(infrared.helpers, "async_send_command", new_callable=AsyncMock) as send:
            await self.hass.services.async_call(
                "remote", "send_command", {"entity_id": remote_id, "command": "Volume up"},
                blocking=True,
            )
        replay = send.await_args.args[2]
        self.assertAlmostEqual(replay.modulation, 38_000, delta=200)
        for expected, actual in zip(second, replay.get_raw_timings(), strict=True):
            self.assertAlmostEqual(expected, actual, delta=14)
        self.client.assert_not_called()

    async def test_learn_from_no_match_and_keep_commands_after_timeout(self):
        self.api.match.return_value = {"catalog": CATALOG, "status": "no_match", "candidates": []}
        await self._add(receiver=True)
        self.assertIn("learn_device", (await self._capture(SIGNALS["unknown"]))["menu_options"])
        await self._choose("learn_device")
        await self.manager.async_configure(self.flow_id, {"name": "Lamp", "device_type": "Light"})
        await self._learn({"button": "Brighter"}, SIGNALS["initial"]["timings"])
        await self._choose("learn_button")
        with patch.object(config_flow, "capture_frame", side_effect=TimeoutError):
            await self.manager.async_configure(self.flow_id, {"button": "Dimmer"})
            await asyncio.sleep(0)
            menu = await self.manager.async_configure(self.flow_id)
        self.assertEqual(menu["description_placeholders"]["count"], "1")
        self.assertIn("save", menu["menu_options"])

    async def test_aborting_capture_removes_native_listener(self):
        await self._add(receiver=True)
        await self._choose("capture")
        await asyncio.sleep(0)
        self.assertEqual(len(self._callbacks), 1)
        self.manager.async_abort(self.flow_id)
        await asyncio.sleep(0)
        self.assertFalse(self._callbacks)
        self.api.match.assert_not_awaited()

    async def test_native_tasmota_emitter_and_receiver(self):
        subscriptions = {}
        original_has_entries = self.hass.config_entries.async_has_entries

        async def subscribe(_hass, topic, receive):
            subscriptions.setdefault(topic, []).append(receive)
            return lambda: subscriptions[topic].remove(receive)

        def has_entries(domain, **kwargs):
            return domain == "mqtt" or original_has_entries(domain, **kwargs)

        with (
            patch.object(self.hass.config_entries, "async_has_entries", side_effect=has_entries),
            patch.object(mqtt, "async_wait_for_mqtt_client", new=AsyncMock(return_value=True)),
            patch.object(mqtt, "async_subscribe", side_effect=subscribe),
            patch.object(mqtt, "async_subscribe_connection_status"),
            patch.object(mqtt, "async_publish", new_callable=AsyncMock) as publish,
        ):
            result = await self.manager.async_init(
                (self.entry.entry_id, BRIDGE), context={"source": "user"},
            )
            flow_id = result["flow_id"]
            invalid = await self.manager.async_configure(flow_id, {"mqtt_topic": "+", "receiver": True})
            self.assertEqual(invalid["errors"]["mqtt_topic"], "invalid_topic")
            result = await self.manager.async_configure(
                flow_id, {"mqtt_topic": "fixture_bridge", "receiver": True},
            )
            self.assertEqual(result["type"], FlowResultType.CREATE_ENTRY)
            await self.hass.async_block_till_done()
            (emitter,) = infrared.async_get_emitters(self.hass)
            (receiver,) = infrared.async_get_receivers(self.hass)
            self.assertEqual(self.hass.states.get(emitter).state, "unavailable")
            for notify in subscriptions["tele/fixture_bridge/LWT"]:
                notify(SimpleNamespace(payload="Online"))
            command = signals.ProfileCommand(PROFILE["device"]["commands"][0]["pronto"])
            await infrared.async_send_command(self.hass, emitter, command)
            publish.assert_awaited_once_with(
                self.hass, "cmnd/fixture_bridge/irsend", "38,421", retain=False,
            )

            captures = []
            def capture(signal):
                captures.append(signal.timings)
                return True

            unsubscribe = infrared.async_subscribe_receiver(self.hass, receiver, capture)
            receive, = subscriptions["tele/fixture_bridge/RESULT"]
            data = json.dumps({"IrReceived": {"RawData": [9000, 4500, 560, 560, 560, 1690, 560]}})
            receive(SimpleNamespace(retain=True, payload=data))
            self.assertEqual(captures, [])
            receive(SimpleNamespace(retain=False, payload=data))
            self.assertEqual(captures, [[9000, -4500, 560, -560, 560, -1690, 560]])
            unsubscribe()

            for notify in subscriptions["tele/fixture_bridge/LWT"]:
                notify(SimpleNamespace(payload="Offline"))
            with self.assertRaises(HomeAssistantError):
                await infrared.async_send_command(self.hass, emitter, command)
            self.assertEqual(publish.await_count, 1)

            media_profile = {
                **PROFILE,
                "device": {
                    **PROFILE["device"],
                    "metadata": {
                        "deviceType": 19,
                        "power": {"type": "toggle", "toggle": ["PowerToggle"]},
                        "inputs": {"list": [{"name": "Optical", "commands": ["Optical", "Optical"]}]},
                        "timing": {"interKeyDelay": 0},
                    },
                    "commands": [
                        {"name": name, "pronto": "0000 006D 0001 0000 0010 0100"}
                        for name in ("VolumeDown", "VolumeUp", "PowerToggle", "Optical", "Play")
                    ],
                },
            }
            self.api.profile.return_value = media_profile
            self.api.search.return_value = {
                "devices": [{**SPEAKER, "coverage": "playable"}], "next_offset": None,
            }
            with patch.object(config_flow, "async_get_emitters", return_value=[emitter]):
                result = await self.manager.async_init(
                    (self.entry.entry_id, APPLIANCE), context={"source": "user"},
                )
                self.flow_id = result["flow_id"]
                await self.manager.async_configure(self.flow_id, {"emitter": emitter})
            await self.manager.async_configure(self.flow_id, {"brand": "Fixture", "model": "Speaker"})
            await self.manager.async_configure(self.flow_id, {"device": "1"})
            await self._choose("save")
            await self.hass.async_block_till_done()
            for notify in subscriptions["tele/fixture_bridge/LWT"]:
                notify(SimpleNamespace(payload="Online"))
            await self.hass.async_block_till_done()
            (player_id,) = self.hass.states.async_entity_ids("media_player")
            supported = self.hass.states.get(player_id).attributes["supported_features"]
            self.assertTrue(supported & MediaPlayerEntityFeature.VOLUME_STEP)
            self.assertTrue(supported & MediaPlayerEntityFeature.SELECT_SOURCE)
            self.assertFalse(supported & (MediaPlayerEntityFeature.TURN_ON | MediaPlayerEntityFeature.TURN_OFF))
            self.api.reset_mock()
            await self.hass.services.async_call(
                "media_player", "select_source",
                {"entity_id": player_id, "source": "Optical"}, blocking=True,
            )
            self.assertEqual(publish.await_count, 3)
            self.assertEqual(self.hass.states.get(player_id).attributes["source"], "Optical")
            await self.hass.services.async_call(
                "media_player", "media_play", {"entity_id": player_id}, blocking=True,
            )
            self.assertEqual(publish.await_count, 4)
            self.api.profile.assert_not_awaited()
