"""Add appliances from the catalog or learn commands from a physical remote."""

import asyncio
import re
from typing import Any

import voluptuous as vol
from infrared_remotes_client import DEFAULT_URL, CatalogClient, CatalogError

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
    EntitySelector,
    EntitySelectorConfig,
    SelectOptionDict,
    SelectSelector,
    SelectSelectorConfig,
)

from .const import (
    APPLIANCE, BRIDGE, CONF_EMITTER, CONF_MQTT_TOPIC, CONF_POWER_SENSOR, CONF_PROFILE, CONF_RECEIVER,
    CONF_TOKEN, DOMAIN, MAX_CAPTURES,
)
from .signals import ProfileCommand, capture_frame, decode_match_key, learned_pronto


_POWER_SENSOR_SELECTOR = EntitySelector(EntitySelectorConfig(domain="binary_sensor"))
_LEARNED_TYPE = "learned_type"
_VOLUME_BUTTONS = ("Volume up", "Volume down", "Mute")
_PLAYBACK_BUTTONS = ("Play", "Pause", "Stop", "Previous", "Next")
_NAVIGATION_BUTTONS = ("Home", "Up", "Down", "Left", "Right", "OK", "Back")
_BUTTONS_BY_TYPE = {
    "TV": ("Power", "Input", *_VOLUME_BUTTONS, "Channel up", "Channel down", *_NAVIGATION_BUTTONS),
    "Set-top box": ("Power", "Channel up", "Channel down", "Guide", *_NAVIGATION_BUTTONS),
    "Soundbar / speaker": ("Power", "Input", *_VOLUME_BUTTONS),
    "AV receiver": ("Power", "Input", *_VOLUME_BUTTONS),
    "Media player": ("Power", *_PLAYBACK_BUTTONS, *_NAVIGATION_BUTTONS),
    "Projector": ("Power on", "Power off", "Power", "Input", *_NAVIGATION_BUTTONS),
    "Light": ("Power on", "Power off", "Power", "Brighter", "Dimmer", "Color", "Mode"),
    "Climate / air conditioner": ("Power off", "Cool 24°C", "Heat 21°C", "Fan only", "Dry", "Swing"),
    "Fan": ("Power", "Speed up", "Speed down", "Oscillate", "Timer"),
    "Blinds / curtains": ("Open", "Stop", "Close"),
    "Other": ("Power",),
}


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
        await self.async_set_unique_id(DEFAULT_URL)
        self._abort_if_unique_id_configured()
        try:
            await CatalogClient(async_get_clientsession(self.hass)).metadata()
        except CatalogError:
            return self.async_show_form(
                step_id="user", data_schema=vol.Schema({}),
                errors={"base": "cannot_connect"},
            )
        return self.async_create_entry(title="Universal Infrared (IR) Remotes", data={})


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
        self._filters: dict[str, str] = {}
        self._device_types: dict[str, str] | None = None
        self._offset = 0
        self._profile: dict = {}
        self._expected_catalog: dict | None = None
        self._learned: dict[str, str] = {}
        self._learn_name = ""
        self._learn_notice = ""

    def _client(self) -> CatalogClient:
        data = self._get_entry().data
        session = async_get_clientsession(self.hass)
        url = data.get(CONF_URL, DEFAULT_URL)
        if url == DEFAULT_URL:
            return CatalogClient(session)
        return CatalogClient(session, url, data.get(CONF_TOKEN))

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
            if not self._hardware.get(CONF_RECEIVER):
                return await self.async_step_lookup()
            return await self.async_step_method()
        fields = {vol.Required(CONF_EMITTER): choices(emitters)}
        if receivers:
            fields[vol.Optional(CONF_RECEIVER)] = choices(receivers)
        fields[vol.Optional(CONF_POWER_SENSOR)] = _POWER_SENSOR_SELECTOR
        return self.async_show_form(step_id="user", data_schema=vol.Schema(fields))

    async def async_step_reconfigure(self, user_input: dict | None = None) -> SubentryFlowResult:
        subentry = self._get_reconfigure_subentry()
        if _LEARNED_TYPE in subentry.data[CONF_PROFILE]:
            self._hardware = dict(subentry.data)
            self._profile = self._hardware.pop(CONF_PROFILE)
            return await self.async_step_learn_receiver()
        if user_input is not None:
            data = dict(subentry.data)
            data.pop(CONF_POWER_SENSOR, None)
            data.update(user_input)
            return self.async_update_and_abort(self._get_entry(), subentry, data=data)
        schema = self.add_suggested_values_to_schema(
            vol.Schema({vol.Optional(CONF_POWER_SENSOR): _POWER_SENSOR_SELECTOR}),
            subentry.data,
        )
        return self.async_show_form(step_id="reconfigure", data_schema=schema)

    async def async_step_method(self, _input: dict | None = None) -> SubentryFlowResult:
        options = ["lookup"]
        if self._hardware.get(CONF_RECEIVER):
            options.insert(0, "capture")
            options.append("learn_device")
        return self.async_show_menu(step_id="method", menu_options=options)

    async def async_step_learn_device(self, user_input: dict | None = None) -> SubentryFlowResult:
        errors = {}
        if user_input is not None:
            name = user_input["name"].strip()
            if name:
                self._profile = {
                    _LEARNED_TYPE: user_input["device_type"],
                    "device": {"brand": None, "model": name, "commands": []},
                }
                return await self.async_step_learn_commands()
            errors["name"] = "name_required"
        return self.async_show_form(
            step_id="learn_device", errors=errors,
            data_schema=vol.Schema({
                vol.Required("name"): str,
                vol.Required("device_type", default="Other"):
                    choices({name: name for name in _BUTTONS_BY_TYPE}),
            }),
        )

    async def async_step_learn_receiver(self, user_input: dict | None = None) -> SubentryFlowResult:
        receivers = self._hardware_choices(async_get_receivers(self.hass))
        if not receivers:
            return self.async_abort(reason="no_receivers")
        if user_input is not None:
            self._hardware.update(user_input)
            return await self.async_step_learn_commands()
        return self.async_show_form(
            step_id="learn_receiver",
            data_schema=self.add_suggested_values_to_schema(
                vol.Schema({vol.Required(CONF_RECEIVER): choices(receivers)}),
                {CONF_RECEIVER: self._hardware[CONF_RECEIVER]}
                if self._hardware.get(CONF_RECEIVER) in receivers else {},
            ),
        )

    def _commands(self) -> dict[str, str]:
        return {
            command["name"]: command["pronto"] for command in self._profile["device"]["commands"]
        } | self._learned

    async def async_step_learn_commands(self, _input: dict | None = None) -> SubentryFlowResult:
        commands = self._commands()
        options = ["learn_button"]
        if commands:
            options.append("test_command")
        if self._learned:
            options.append("save")
        return self.async_show_menu(
            step_id="learn_commands", menu_options=options,
            description_placeholders={
                "model": self._title(), "count": str(len(commands)),
                "notice": self._learn_notice,
            },
        )

    async def async_step_learn_button(self, user_input: dict | None = None) -> SubentryFlowResult:
        commands = self._commands()
        suggested = _BUTTONS_BY_TYPE[self._profile[_LEARNED_TYPE]]
        errors = {}
        if user_input is not None:
            selected = user_input.get("button")
            name = user_input.get("custom_button", "").strip()
            if bool(selected) == bool(name):
                errors["base"] = "choose_one_button"
            elif name and any(name.casefold() == existing.casefold() for existing in commands):
                errors["custom_button"] = "button_already_learned"
            else:
                self._learn_name = selected or next(
                    (button for button in suggested if button.casefold() == name.casefold()), name,
                )
                return await self.async_step_learn_listen()
        buttons = dict.fromkeys((*suggested, *commands))
        return self.async_show_form(
            step_id="learn_button", errors=errors,
            data_schema=vol.Schema({
                vol.Optional("button"): choices({
                    name: f"{name} ↻" if name in commands else name for name in buttons
                }),
                vol.Optional("custom_button"): str,
            }),
        )

    async def async_step_learn_listen(self, _input: dict | None = None) -> SubentryFlowResult:
        if self._capture_task is None:
            self._capture_task = self.hass.async_create_task(
                self._learn_press(), "Infrared remotes learn button",
            )
        if not self._capture_task.done():
            return self.async_show_progress(
                step_id="learn_listen", progress_action="listening_for_command",
                description_placeholders={"command": self._learn_name},
                progress_task=self._capture_task,
            )
        self._capture_task.result()
        self._capture_task = None
        return self.async_show_progress_done(next_step_id="learn_commands")

    async def _learn_press(self) -> None:
        try:
            signal = await capture_frame(self.hass, self._hardware[CONF_RECEIVER])
            self._learned[self._learn_name] = learned_pronto(signal)
        except asyncio.TimeoutError:
            self._learn_notice = self._result_message("capture_timed_out")
        except HomeAssistantError:
            self._learn_notice = self._result_message("receiver_unavailable")
        except ValueError:
            self._learn_notice = "The captured signal could not be saved. Try another press."
        else:
            self._learn_notice = f"Captured {self._learn_name}."

    async def async_step_lookup(self, user_input: dict | None = None) -> SubentryFlowResult:
        self._expected_catalog = None
        if user_input is None:
            return await self._lookup_form()
        self._filters = {key: value.strip() for key, value in user_input.items() if value.strip()}
        if not self._filters:
            return await self._lookup_form({"base": "missing_filters"})
        errors = {
            key: "filter_too_long" for key in ("brand", "model")
            if len(self._filters.get(key, "").encode("utf-8")) > 160
        }
        if errors:
            return await self._lookup_form(errors)
        self._offset = 0
        return await self._lookup_page()

    async def _lookup_form(self, errors: dict[str, str] | None = None) -> SubentryFlowResult:
        errors = errors or {}
        if self._device_types is None:
            try:
                data = await self._client().device_types()
            except CatalogError:
                errors.setdefault("base", "device_types_unavailable")
            else:
                self._device_types = {str(item["id"]): item["label"] for item in data["device_types"]}
        fields = {vol.Optional("brand"): str, vol.Optional("model"): str}
        if self._device_types:
            fields[vol.Optional("device_type")] = choices(self._device_types)
        return self.async_show_form(
            step_id="lookup",
            data_schema=self.add_suggested_values_to_schema(vol.Schema(fields), self._filters),
            errors=errors,
        )

    async def _lookup_page(self) -> SubentryFlowResult:
        try:
            device_type = self._filters.get("device_type")
            page = await self._client().search(
                brand=self._filters.get("brand"),
                model=self._filters.get("model"),
                device_type=int(device_type) if device_type is not None else None,
                offset=self._offset,
            )
        except CatalogError:
            return await self._lookup_form({"base": "cannot_connect"})
        self._results = {
            str(model["id"]): f'{model["brand"]} {model["model"]}'
            for model in page["devices"] if model["coverage"] in {"playable", "partial"}
        }
        self._next_offset = page.get("next_offset")
        if self._next_offset is None:
            if self._results:
                return await self.async_step_choose_profile()
            if self._hardware.get(CONF_RECEIVER):
                return await self.async_step_lookup_results()
            return await self._lookup_form({"base": "no_profiles"})
        return await self.async_step_lookup_results()

    async def async_step_lookup_results(self, _input: dict | None = None) -> SubentryFlowResult:
        options = ["lookup"]
        if self._results:
            options.insert(0, "choose_profile")
        if self._next_offset is not None:
            options.insert(int(bool(self._results)), "lookup_more")
        if self._hardware.get(CONF_RECEIVER):
            options.append("learn_device")
        return self.async_show_menu(
            step_id="lookup_results", menu_options=options,
            description_placeholders={"result": "" if self._results else "No usable profiles on this page."},
        )

    async def async_step_lookup_more(self, _input: dict | None = None) -> SubentryFlowResult:
        if self._next_offset is None:
            return await self._lookup_form({"base": "no_profiles"})
        self._offset = self._next_offset
        return await self._lookup_page()

    async def async_step_capture(self, _input: dict | None = None) -> SubentryFlowResult:
        if not self._hardware.get(CONF_RECEIVER):
            return await self.async_step_method()
        self._capture_command = self._match.get("next_command")
        return await self.async_step_listen()

    async def async_step_capture_any(self, _input: dict | None = None) -> SubentryFlowResult:
        if not self._hardware.get(CONF_RECEIVER):
            return await self.async_step_method()
        self._capture_command = None
        return await self.async_step_listen()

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
            frame = (await capture_frame(self.hass, self._hardware[CONF_RECEIVER])).timings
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
        options.extend(("restart_capture", "lookup", "learn_device"))
        return self.async_show_menu(
            step_id="capture_result", menu_options=options,
            description_placeholders={"result": message},
        )

    @staticmethod
    def _result_message(status: str) -> str:
        return {
            "matched": "The signal matches a command set. Select the model to continue.",
            "ambiguous": "Several command sets match. Try another button or select a model.",
            "no_match": "No profile matched. Try another capture, search the catalog, or learn your own buttons.",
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
                    self._expected_catalog = None
                    return await self._lookup_form({"base": "catalog_changed"})
                if profile["device"]["commands"]:
                    self._profile = profile
                    return await self.async_step_prepare_save()
                error = "no_profiles"
        return self.async_show_form(
            step_id="choose_profile",
            data_schema=vol.Schema({vol.Required("device"): choices(self._results)}),
            errors={"base": error} if error else {},
        )

    async def async_step_prepare_save(self, _input: dict | None = None) -> SubentryFlowResult:
        return self.async_show_menu(
            step_id="prepare_save", menu_options=["save", "test_command"],
            description_placeholders={"model": self._title()},
        )

    async def async_step_test_command(self, user_input: dict | None = None) -> SubentryFlowResult:
        commands = self._commands()
        error = None
        if user_input is not None:
            try:
                command = ProfileCommand(commands[user_input["command"]])
                await async_send_command(self.hass, self._hardware[CONF_EMITTER], command)
            except (HomeAssistantError, ValueError):
                if _LEARNED_TYPE in self._profile:
                    self._learn_notice = "Could not send this command through the selected emitter."
                    return await self.async_step_learn_commands()
                error = "send_failed"
            else:
                if _LEARNED_TYPE in self._profile:
                    self._learn_notice = f"Sent {user_input['command']}."
                    return await self.async_step_learn_commands()
                return await self.async_step_prepare_save()
        return self.async_show_form(
            step_id="test_command",
            data_schema=vol.Schema({vol.Required("command"): choices({name: name for name in commands})}),
            errors={"base": error} if error else {},
        )

    def _title(self) -> str:
        device = self._profile["device"]
        if _LEARNED_TYPE in self._profile:
            return device["model"]
        return f'{device["brand"]} {device["model"]}'

    async def async_step_save(self, _input: dict | None = None) -> SubentryFlowResult:
        if _LEARNED_TYPE in self._profile:
            subentry = self._get_reconfigure_subentry() if self.source == "reconfigure" else None
            if subentry is not None:
                self._profile = subentry.data[CONF_PROFILE]
            profile = {
                **self._profile,
                "device": {
                    **self._profile["device"],
                    "commands": [
                        {"name": name, "pronto": pronto}
                        for name, pronto in self._commands().items()
                    ],
                },
            }
            if subentry is not None:
                return self.async_update_and_abort(
                    self._get_entry(), subentry,
                    data_updates={CONF_PROFILE: profile, CONF_RECEIVER: self._hardware[CONF_RECEIVER]},
                )
            self._profile = profile
        return self.async_create_entry(
            title=self._title(), data={**self._hardware, CONF_PROFILE: self._profile},
        )
