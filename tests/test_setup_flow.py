"""Exercise the setup flow on a temporary Home Assistant Core instance."""

import asyncio
import json
from pathlib import Path
import tempfile
import unittest
from unittest.mock import AsyncMock, patch

from homeassistant import loader
from homeassistant.config_entries import ConfigEntries, ConfigEntryState
from homeassistant.core import HomeAssistant
from homeassistant.data_entry_flow import FlowResultType
from homeassistant.helpers import device_registry, entity_registry, frame

from custom_components.infrared_remotes import config_flow, signals
from custom_components.infrared_remotes.const import APPLIANCE, CONF_PROFILE, DOMAIN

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
        loader.async_setup(self.hass)
        frame.async_setup(self.hass)
        device_registry.async_setup(self.hass)
        self.hass.config.skip_pip = True
        self.hass.config_entries = ConfigEntries(self.hass, {})
        await self.hass.config_entries.async_initialize()
        await asyncio.gather(
            device_registry.async_load(self.hass, load_empty=True),
            entity_registry.async_load(self.hass, load_empty=True),
        )
        self.api = AsyncMock()
        self.api.metadata.return_value = CATALOG
        self.api.profile.return_value = PROFILE
        self.enterContext(patch.object(config_flow, "async_get_clientsession"))
        self.enterContext(patch.object(config_flow, "CatalogClient", return_value=self.api))
        self.enterContext(patch.object(config_flow, "async_get_emitters", return_value=["infrared.fixture_tx"]))
        self.enterContext(patch.object(config_flow, "async_get_receivers", return_value=["infrared.fixture_rx"]))
        self.send = self.enterContext(patch.object(config_flow, "async_send_command", new_callable=AsyncMock))
        self._callbacks = []

        def subscribe(_hass, entity_id, receive):
            self.assertEqual(entity_id, "infrared.fixture_rx")
            self._callbacks.append(receive)
            return lambda: self._callbacks.remove(receive)

        self.enterContext(patch.object(signals, "async_subscribe_receiver", side_effect=subscribe))
        flow = await self.hass.config_entries.flow.async_init(DOMAIN, context={"source": "user"})
        result = await self.hass.config_entries.flow.async_configure(
            flow["flow_id"], {"url": "https://fixture.invalid", "token": "a" * 32},
        )
        self.assertEqual(result["type"], FlowResultType.CREATE_ENTRY)
        self.entry = result["result"]
        self.assertEqual(self.entry.state, ConfigEntryState.LOADED)
        self.manager = self.hass.config_entries.subentries

    async def asyncTearDown(self):
        await self.hass.async_stop(force=True)

    async def _add(self, receiver=False):
        result = await self.manager.async_init(
            (self.entry.entry_id, APPLIANCE), context={"source": "user"},
        )
        self.flow_id = result["flow_id"]
        hardware = {"emitter": "infrared.fixture_tx"}
        if receiver:
            hardware["receiver"] = "infrared.fixture_rx"
        return await self.manager.async_configure(self.flow_id, hardware)

    async def _choose(self, destination):
        return await self.manager.async_configure(self.flow_id, {"next_step_id": destination})

    async def _capture(self, fixture):
        progress = await self.manager.async_configure(self.flow_id, {})
        self.assertEqual(progress["type"], FlowResultType.SHOW_PROGRESS)
        await asyncio.sleep(0)
        self.assertEqual(len(self._callbacks), 1)
        self.assertFalse(self._callbacks[0](signals.InfraredReceivedSignal(timings=SIGNALS["repeat_only"]["timings"])))
        self.assertTrue(self._callbacks[0](signals.InfraredReceivedSignal(timings=fixture["timings"])))
        await asyncio.sleep(0)
        return await self.manager.async_configure(self.flow_id)

    async def test_lookup_transmit_only_and_save(self):
        method = await self._add()
        self.assertEqual(method["menu_options"], ["lookup"])
        self.api.search.return_value = {"devices": [{**SPEAKER, "coverage": "playable"}], "next_offset": None}
        await self._choose("lookup")
        await self.manager.async_configure(self.flow_id, {"query": "Fixture Speaker"})
        await self._choose("choose_profile")
        await self.manager.async_configure(self.flow_id, {"device": "1"})
        await self._choose("confirm")
        result = await self.manager.async_configure(self.flow_id, {})
        self.assertEqual(result["type"], FlowResultType.CREATE_ENTRY)
        self.assertEqual(self.entry.get_subentries_of_type(APPLIANCE)[0].data[CONF_PROFILE], PROFILE)
        self.send.assert_not_awaited()
        await self.hass.async_block_till_done()
        self.assertEqual(self.entry.state, ConfigEntryState.LOADED)
        self.assertTrue(self.hass.states.async_entity_ids("remote"))
        self.assertTrue(self.hass.states.async_entity_ids("button"))

    async def test_match_prompts_for_followup_and_requires_confirmation(self):
        self.api.match.side_effect = [
            {"catalog": CATALOG, "status": "ambiguous", "next_command": "Mute",
             "candidates": [{"models": [SPEAKER, ALIAS]}, {"models": [RECEIVER]}]},
            {"catalog": CATALOG, "status": "matched", "next_command": None,
             "candidates": [{"models": [SPEAKER, ALIAS]}]},
        ]
        await self._add(receiver=True)
        self.assertEqual((await self._choose("capture"))["step_id"], "capture_any")
        first = await self._capture(SIGNALS["initial"])
        self.assertIn("capture", first["menu_options"])
        again = await self._choose("capture")
        self.assertEqual(again["description_placeholders"]["command"], "Mute")
        result = await self._capture(SIGNALS["followup"])
        self.assertIn("choose_profile", result["menu_options"])
        self.api.match.assert_awaited_with([SIGNALS["initial"], SIGNALS["followup"]])
        self.assertEqual(self._callbacks, [])
        await self._choose("choose_profile")
        await self.manager.async_configure(self.flow_id, {"device": "1"})
        self.assertEqual(self.entry.get_subentries_of_type(APPLIANCE), [])
        await self._choose("test_command")
        await self.manager.async_configure(self.flow_id, {"command": "VolumeDown"})
        self.send.assert_awaited_once()
        result = await self.manager.async_configure(self.flow_id, {})
        self.assertEqual(result["type"], FlowResultType.CREATE_ENTRY)
        self.assertEqual(len(self.entry.get_subentries_of_type(APPLIANCE)), 1)

    async def test_aborting_capture_removes_native_listener(self):
        await self._add(receiver=True)
        await self._choose("capture")
        await self.manager.async_configure(self.flow_id, {})
        await asyncio.sleep(0)
        self.assertEqual(len(self._callbacks), 1)
        self.manager.async_abort(self.flow_id)
        await asyncio.sleep(0)
        self.assertFalse(self._callbacks)
        self.api.match.assert_not_awaited()
