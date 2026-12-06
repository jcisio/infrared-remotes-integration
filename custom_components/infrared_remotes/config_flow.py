"""Set up a catalog and add appliances with lookup or native IR capture."""

import asyncio
import re
from typing import Any

import voluptuous as vol
from infrared_remotes_client import CatalogAuthError, CatalogClient, CatalogError, catalog_url

from homeassistant.components.infrared import (
    async_get_emitters,
    async_get_receivers,
    async_send_command,
)
from homeassistant.config_entries import (
    ConfigEntry,
    ConfigFlow,
    ConfigFlowResult,
    ConfigSubentryFlow,
    SubentryFlowResult,
)
from homeassistant.const import CONF_URL
from homeassistant.core import callback
from homeassistant.exceptions import HomeAssistantError
from homeassistant.helpers.aiohttp_client import async_get_clientsession
from homeassistant.helpers.selector import (
    SelectOptionDict,
    SelectSelector,
    SelectSelectorConfig,
    TextSelector,
    TextSelectorConfig,
    TextSelectorType,
)

from .const import (
    APPLIANCE, BRIDGE, CONF_EMITTER, CONF_MQTT_TOPIC, CONF_PROFILE, CONF_RECEIVER,
    CONF_TOKEN, DOMAIN, MAX_CAPTURES,
)
from .signals import ProfileCommand, capture_frame, decode_match_key


def choices(values: dict[str, str]) -> SelectSelector:
    return SelectSelector(SelectSelectorConfig(options=[
        SelectOptionDict(value=value, label=label) for value, label in values.items()
    ]))


class InfraredRemotesConfigFlow(ConfigFlow, domain=DOMAIN):
    """Configure a catalog API connection."""

    VERSION = 1

    @classmethod
    @callback
    def async_get_supported_subentry_types(
        cls, config_entry: ConfigEntry,
    ) -> dict[str, type[ConfigSubentryFlow]]:
        return {BRIDGE: TasmotaBridgeFlow, APPLIANCE: ApplianceFlow}

    async def async_step_user(self, user_input: dict | None = None) -> ConfigFlowResult:
        errors = {}
        if user_input is not None:
            try:
                url = catalog_url(user_input[CONF_URL])
                token = user_input[CONF_TOKEN].strip()
                if len(token) < 32 or not token.isascii() or not token.isprintable() or ' ' in token:
                    return self._show_user({"base": "invalid_auth"})
                client = CatalogClient(async_get_clientsession(self.hass), url, token)
                await client.metadata()
            except ValueError:
                errors["base"] = "invalid_url"
            except CatalogAuthError:
                errors["base"] = "invalid_auth"
            except CatalogError:
                errors["base"] = "cannot_connect"
            else:
                await self.async_set_unique_id(url)
                self._abort_if_unique_id_configured()
                return self.async_create_entry(
                    title="Infrared remotes", data={CONF_URL: url, CONF_TOKEN: token},
                )
        return self._show_user(errors)

    def _show_user(self, errors: dict[str, str]) -> ConfigFlowResult:
        return self.async_show_form(
            step_id="user",
            data_schema=vol.Schema({
                vol.Required(CONF_URL): TextSelector(TextSelectorConfig(type=TextSelectorType.URL)),
                vol.Required(CONF_TOKEN): TextSelector(TextSelectorConfig(type=TextSelectorType.PASSWORD)),
            }),
            errors=errors,
        )


class TasmotaBridgeFlow(ConfigSubentryFlow):
    """Register a Tasmota bridge using its existing MQTT device topic."""

    async def async_step_user(self, user_input: dict | None = None) -> SubentryFlowResult:
        entries = self.hass.config_entries
        if not entries.async_has_entries("mqtt", include_disabled=False, include_ignore=False):
            return self.async_abort(reason="mqtt_required")
        errors = {}
        if user_input is not None:
            topic = user_input[CONF_MQTT_TOPIC].strip()
            if re.fullmatch(r"[a-zA-Z0-9_-]{1,128}", topic) is None:
                errors[CONF_MQTT_TOPIC] = "invalid_topic"
            elif any(
                bridge.unique_id == topic
                for entry in entries.async_entries(DOMAIN)
                for bridge in entry.get_subentries_of_type(BRIDGE)
            ):
                errors[CONF_MQTT_TOPIC] = "duplicate_topic"
            else:
                return self.async_create_entry(
                    title=f"Tasmota {topic}",
                    data={CONF_MQTT_TOPIC: topic, CONF_RECEIVER: user_input[CONF_RECEIVER]},
                    unique_id=topic,
                )
        return self.async_show_form(
            step_id="user",
            data_schema=vol.Schema({
                vol.Required(CONF_MQTT_TOPIC): str,
                vol.Required(CONF_RECEIVER, default=True): bool,
            }),
            errors=errors,
        )


class ApplianceFlow(ConfigSubentryFlow):
    """Collect evidence and save the complete profile after confirmation."""

    def __init__(self) -> None:
        self._hardware: dict[str, str] = {}
        self._captures: list[dict] = []
        self._match: dict = {}
        self._capture_task: asyncio.Task | None = None
        self._capture_error: str | None = None
        self._capture_command: str | None = None
        self._results: dict[str, str] = {}
        self._next_offset: int | None = None
        self._query = ""
        self._offset = 0
        self._profile: dict = {}
        self._expected_catalog: dict | None = None

    def _client(self) -> CatalogClient:
        entry = self._get_entry()
        return CatalogClient(
            async_get_clientsession(self.hass), entry.data[CONF_URL], entry.data[CONF_TOKEN],
        )

    def _hardware_choices(self, entities: list[str]) -> dict[str, str]:
        result = {}
        for entity in entities:
            state = self.hass.states.get(entity)
            result[entity] = f"{state.name} ({entity})" if state else entity
        return result

    async def async_step_user(self, user_input: dict | None = None) -> SubentryFlowResult:
        emitters = self._hardware_choices(async_get_emitters(self.hass))
        receivers = self._hardware_choices(async_get_receivers(self.hass))
        if not emitters:
            return self.async_abort(reason="no_emitters")
        if user_input is not None:
            self._hardware = user_input
            return await self.async_step_method()
        fields = {vol.Required(CONF_EMITTER): choices(emitters)}
        if receivers:
            fields[vol.Optional(CONF_RECEIVER)] = choices(receivers)
        return self.async_show_form(step_id="user", data_schema=vol.Schema(fields))

    async def async_step_method(self, _input: dict | None = None) -> SubentryFlowResult:
        options = ["lookup"]
        if self._hardware.get(CONF_RECEIVER):
            options.insert(0, "capture")
        return self.async_show_menu(step_id="method", menu_options=options)

    async def async_step_lookup(self, user_input: dict | None = None) -> SubentryFlowResult:
        self._expected_catalog = None
        if user_input is not None:
            self._query = user_input["query"].strip()
            self._offset = 0
            return await self._lookup_page()
        return self._lookup_form()

    def _lookup_form(self, error: str | None = None) -> SubentryFlowResult:
        return self.async_show_form(
            step_id="lookup",
            data_schema=vol.Schema({vol.Required("query"): vol.All(str, vol.Length(min=1, max=160))}),
            errors={"base": error} if error else {},
        )

    async def _lookup_page(self) -> SubentryFlowResult:
        try:
            page = await self._client().search(self._query, self._offset)
        except CatalogError:
            return self._lookup_form("cannot_connect")
        self._results = {
            str(model["id"]): f'{model["brand"]} {model["model"]}'
            for model in page["devices"] if model["coverage"] in {"playable", "partial"}
        }
        self._next_offset = page.get("next_offset")
        if not self._results and self._next_offset is None:
            return self._lookup_form("no_profiles")
        return await self.async_step_lookup_results()

    async def async_step_lookup_results(self, _input: dict | None = None) -> SubentryFlowResult:
        options = ["lookup"]
        if self._results:
            options.insert(0, "choose_profile")
        if self._next_offset is not None:
            options.insert(int(bool(self._results)), "lookup_more")
        return self.async_show_menu(step_id="lookup_results", menu_options=options)

    async def async_step_lookup_more(self, _input: dict | None = None) -> SubentryFlowResult:
        if self._next_offset is None:
            return self._lookup_form("no_profiles")
        self._offset = self._next_offset
        return await self._lookup_page()

    async def async_step_capture(self, user_input: dict | None = None) -> SubentryFlowResult:
        if not self._hardware.get(CONF_RECEIVER):
            return await self.async_step_method()
        command = self._match.get("next_command")
        if command is None:
            return await self.async_step_capture_any(user_input)
        if user_input is not None:
            self._capture_command = command
            return await self.async_step_listen()
        return self.async_show_form(
            step_id="capture", data_schema=vol.Schema({}),
            description_placeholders={"command": command}, last_step=False,
        )

    async def async_step_capture_any(self, user_input: dict | None = None) -> SubentryFlowResult:
        if not self._hardware.get(CONF_RECEIVER):
            return await self.async_step_method()
        if user_input is not None:
            self._capture_command = None
            return await self.async_step_listen()
        return self.async_show_form(step_id="capture_any", data_schema=vol.Schema({}), last_step=False)

    async def async_step_listen(self, _input: dict | None = None) -> SubentryFlowResult:
        if self._capture_task is None:
            if len(self._captures) >= MAX_CAPTURES:
                return await self.async_step_capture_result()
            self._capture_task = self.hass.async_create_task(
                self._capture_and_match(), "Infrared remotes remote capture",
            )
        if not self._capture_task.done():
            command = self._capture_command
            return self.async_show_progress(
                step_id="listen",
                progress_action="listening_for_command" if command else "listening",
                description_placeholders={"command": command} if command else None,
                progress_task=self._capture_task,
            )
        self._capture_task.result()
        self._capture_task = None
        return self.async_show_progress_done(next_step_id="capture_result")

    async def _capture_and_match(self) -> None:
        self._capture_error = None
        try:
            frame = await capture_frame(self.hass, self._hardware[CONF_RECEIVER])
        except asyncio.TimeoutError:
            self._capture_error = "capture_timed_out"
            return
        except HomeAssistantError:
            self._capture_error = "receiver_unavailable"
            return

        capture: dict[str, Any] = {"timings": frame}
        if decoded := decode_match_key(frame):
            capture["decoded"] = decoded
        if self._capture_command is not None:
            capture["command"] = self._capture_command
        pending = [*self._captures, capture]
        try:
            result = await self._client().match(pending)
        except CatalogError:
            self._capture_error = "cannot_connect"
            return
        if self._captures and result["status"] == "no_match":
            self._capture_error = "followup_no_match"
            return
        self._captures = pending
        self._match = result
        self._expected_catalog = result.get("catalog")

    async def async_step_capture_result(self, _input: dict | None = None) -> SubentryFlowResult:
        match_status = self._match.get("status", "no_match")
        status = self._capture_error or match_status
        self._results = {}
        if match_status in {"matched", "ambiguous"}:
            self._results = {
                str(model["id"]): f'{model["brand"]} {model["model"]}'
                for candidate in self._match["candidates"] for model in candidate["models"]
            }
        options = []
        message = self._result_message(status)
        if status not in {"no_match", "matched"} and len(self._captures) < MAX_CAPTURES:
            options.append("capture")
            if command := self._match.get("next_command"):
                options.append("capture_any")
                message = f"{message} Suggested next button: {command}."
        if self._results:
            options.append("choose_profile")
        options.extend(("restart_capture", "lookup"))
        return self.async_show_menu(
            step_id="capture_result", menu_options=options,
            description_placeholders={"result": message},
        )

    @staticmethod
    def _result_message(status: str) -> str:
        return {
            "matched": "The signal matches a command set. Select the model to continue.",
            "ambiguous": "Several command sets match. Try another button or select a model.",
            "no_match": "No profile matched. Restart the capture or look up the model.",
            "followup_no_match": "That button did not narrow the match. Try again or capture a different button.",
            "insufficient_evidence": "Try a different button to narrow the results.",
            "capture_timed_out": "No usable signal was received before the timeout.",
            "receiver_unavailable": "The selected receiver is unavailable.",
            "cannot_connect": "Could not reach the catalog.",
        }[status]

    async def async_step_restart_capture(self, _input: dict | None = None) -> SubentryFlowResult:
        self._captures.clear()
        self._match.clear()
        self._expected_catalog = None
        return await self.async_step_capture()

    async def async_step_choose_profile(self, user_input: dict | None = None) -> SubentryFlowResult:
        error = None
        if user_input is not None:
            try:
                profile = await self._client().profile(int(user_input["device"]))
            except CatalogError:
                error = "cannot_connect"
            else:
                if self._expected_catalog is not None and profile["catalog"] != self._expected_catalog:
                    return await self._lookup_after_change()
                if profile["device"]["commands"]:
                    self._profile = profile
                    return await self.async_step_prepare_save()
                error = "no_profiles"
        return self.async_show_form(
            step_id="choose_profile",
            data_schema=vol.Schema({vol.Required("device"): choices(self._results)}),
            errors={"base": error} if error else {},
        )

    async def _lookup_after_change(self) -> SubentryFlowResult:
        self._expected_catalog = None
        return self._lookup_form("catalog_changed")

    async def async_step_prepare_save(self, _input: dict | None = None) -> SubentryFlowResult:
        return self.async_show_menu(
            step_id="prepare_save", menu_options=["test_command", "confirm"],
            description_placeholders={"model": self._title()},
        )

    async def async_step_test_command(self, user_input: dict | None = None) -> SubentryFlowResult:
        commands = {command["name"]: command["pronto"] for command in self._profile["device"]["commands"]}
        error = None
        if user_input is not None:
            try:
                command = ProfileCommand(commands[user_input["command"]])
                await async_send_command(self.hass, self._hardware[CONF_EMITTER], command)
            except (HomeAssistantError, ValueError):
                error = "send_failed"
            else:
                return await self.async_step_confirm()
        return self.async_show_form(
            step_id="test_command",
            data_schema=vol.Schema({vol.Required("command"): choices({name: name for name in commands})}),
            errors={"base": error} if error else {},
        )

    def _title(self) -> str:
        device = self._profile["device"]
        return f'{device["brand"]} {device["model"]}'

    async def async_step_confirm(self, user_input: dict | None = None) -> SubentryFlowResult:
        if user_input is not None:
            return self.async_create_entry(
                title=self._title(), data={**self._hardware, CONF_PROFILE: self._profile},
            )
        return self.async_show_form(
            step_id="confirm", data_schema=vol.Schema({}),
            description_placeholders={"model": self._title()}, last_step=True,
        )
