"""Config and options flow for the Kasa EC70 recorder."""

from __future__ import annotations

import asyncio
import logging
from pathlib import Path
from typing import Any

import voluptuous as vol

from homeassistant.config_entries import ConfigEntry, ConfigFlow, ConfigFlowResult, OptionsFlow
from homeassistant.const import CONF_HOST, CONF_PASSWORD
from homeassistant.core import HomeAssistant, callback
from homeassistant.data_entry_flow import section
from homeassistant.helpers import selector
from homeassistant.helpers.device_registry import format_mac
from homeassistant.helpers.service_info.dhcp import DhcpServiceInfo

from .const import (
    CONF_AUDIO,
    CONF_AUTH_MODE,
    CONF_EMAIL,
    CONF_EVENTLOG_ENABLED,
    CONF_EVENTLOG_FOLDER,
    CONF_EVENTLOG_KEEP_DAYS,
    CONF_FOLDER,
    CONF_IGNORE_AREAS,
    CONF_MAC,
    CONF_KEYFRAMES_ONLY,
    CONF_MAX_AGE_H,
    CONF_MAX_CLIP,
    CONF_MAX_TOTAL_MIN,
    CONF_MOTION_FPS,
    CONF_MODE,
    CONF_MODE_PRESENCE,
    CONF_NIGHT_END,
    CONF_NIGHT_START,
    CONF_NOTIFY_ACTIONS,
    CONF_NOTIFY_COOLDOWN,
    CONF_NOTIFY_ENABLED,
    CONF_NOTIFY_PAUSED_UNTIL,
    CONF_NOTIFY_ON,
    CONF_NOTIFY_SERVICE,
    CONF_POST_ROLL,
    CONF_PRE_ROLL,
    CONF_SENSITIVITY,
    DEFAULTS,
    DOMAIN,
    NOTIFY_CHOICES,
    OPTION_SECTIONS,
    PROFILE_MODES,
    mode_key,
)
from .media import format_areas, parse_areas
from .kasa_stream import PORT, KasaAuthError, KasaStreamError, make_ssl_context, probe

_LOGGER = logging.getLogger(__name__)


async def _port_open(host: str, port: int, timeout: float = 3) -> bool:
    try:
        _reader, writer = await asyncio.wait_for(asyncio.open_connection(host, port), timeout)
    except (OSError, asyncio.TimeoutError):
        return False
    writer.close()
    return True


def _check_folder(folder: str) -> None:
    path = Path(folder)
    if not path.is_absolute():
        raise ValueError("not absolute")
    path.mkdir(parents=True, exist_ok=True)
    test = path / ".kasa_ec70_write_test"
    test.write_text("ok")
    test.unlink()


async def _validate(hass: HomeAssistant, host: str, email: str, password: str,
                    port: int) -> str:
    ctx = await hass.async_add_executor_job(make_ssl_context)
    return await probe(host, email, password, ctx, port=port)


def _folder_in_use(hass: HomeAssistant, folder: str, ignore: str | None = None) -> bool:
    target = Path(folder).resolve()
    for entry in hass.config_entries.async_entries(DOMAIN):
        if entry.entry_id == ignore:
            continue
        used = entry.options.get(CONF_FOLDER, entry.data.get(CONF_FOLDER))
        if used and Path(used).resolve() == target:
            return True
    return False


class EC70ConfigFlow(ConfigFlow, domain=DOMAIN):
    """Camera address, Kasa account, and where to save clips."""

    VERSION = 1

    async def async_step_user(self, user_input: dict[str, Any] | None = None) -> ConfigFlowResult:
        errors: dict[str, str] = {}
        if user_input is not None:
            host = user_input[CONF_HOST].strip()
            folder = user_input[CONF_FOLDER].strip()
            port = int(user_input.get("port", PORT))
            await self.async_set_unique_id(host)
            self._abort_if_unique_id_configured()
            if _folder_in_use(self.hass, folder):
                errors[CONF_FOLDER] = "folder_in_use"
            else:
                try:
                    await self.hass.async_add_executor_job(_check_folder, folder)
                except (OSError, ValueError):
                    errors[CONF_FOLDER] = "folder_not_writable"
            if not errors:
                try:
                    mode = await _validate(self.hass, host, user_input[CONF_EMAIL],
                                           user_input[CONF_PASSWORD], port)
                except KasaAuthError:
                    errors["base"] = "invalid_auth"
                except KasaStreamError as err:
                    _LOGGER.debug("Cannot reach %s: %s", host, err)
                    errors["base"] = "cannot_connect"
                else:
                    data = {
                        CONF_HOST: host,
                        CONF_EMAIL: user_input[CONF_EMAIL].strip(),
                        CONF_PASSWORD: user_input[CONF_PASSWORD],
                        CONF_AUTH_MODE: mode,
                        CONF_FOLDER: folder,
                    }
                    if port != PORT:
                        data["port"] = port
                    return self.async_create_entry(title=f"Kasa EC70 {host}", data=data)

        defaults = user_input or {}
        schema = vol.Schema({
            vol.Required(CONF_HOST, default=defaults.get(CONF_HOST, "")): str,
            vol.Required(CONF_EMAIL, default=defaults.get(CONF_EMAIL, "")): str,
            vol.Required(CONF_PASSWORD): selector.TextSelector(
                selector.TextSelectorConfig(type=selector.TextSelectorType.PASSWORD)),
            vol.Required(CONF_FOLDER, default=defaults.get(CONF_FOLDER, "/media/kasa_ec70")): str,
        })
        return self.async_show_form(step_id="user", data_schema=schema, errors=errors)

    async def async_step_dhcp(self, discovery_info: DhcpServiceInfo) -> ConfigFlowResult:
        """A TP-Link device appeared on the network (or changed IP address)."""
        host = discovery_info.ip
        mac = format_mac(discovery_info.macaddress)
        for entry in self._async_current_entries():
            if entry.data.get(CONF_MAC) == mac:
                if entry.data.get(CONF_HOST) != host:
                    # Same camera, new address: follow it. The entry's ID stays the same.
                    self.hass.config_entries.async_update_entry(
                        entry, data={**entry.data, CONF_HOST: host})
                    self.hass.config_entries.async_schedule_reload(entry.entry_id)
                return self.async_abort(reason="already_configured")
            if entry.data.get(CONF_HOST) == host or entry.unique_id == host:
                if not entry.data.get(CONF_MAC):
                    # Learn the MAC so a later address change can be followed.
                    self.hass.config_entries.async_update_entry(
                        entry, data={**entry.data, CONF_MAC: mac})
                return self.async_abort(reason="already_configured")
        # Many TP-Link devices match; only Kasa cameras serve their stream port.
        if not await _port_open(host, PORT):
            return self.async_abort(reason="not_kasa_camera")
        await self.async_set_unique_id(host)
        self._abort_if_unique_id_configured()
        self._discovered = {"host": host, "mac": mac}
        self.context["title_placeholders"] = {"host": host}
        return await self.async_step_discovery_confirm()

    async def async_step_discovery_confirm(
        self, user_input: dict[str, Any] | None = None
    ) -> ConfigFlowResult:
        host = self._discovered["host"]
        errors: dict[str, str] = {}
        if user_input is not None:
            folder = user_input[CONF_FOLDER].strip()
            if _folder_in_use(self.hass, folder):
                errors[CONF_FOLDER] = "folder_in_use"
            else:
                try:
                    await self.hass.async_add_executor_job(_check_folder, folder)
                except (OSError, ValueError):
                    errors[CONF_FOLDER] = "folder_not_writable"
            if not errors:
                try:
                    mode = await _validate(self.hass, host, user_input[CONF_EMAIL],
                                           user_input[CONF_PASSWORD], PORT)
                except KasaAuthError:
                    errors["base"] = "invalid_auth"
                except KasaStreamError:
                    errors["base"] = "cannot_connect"
                else:
                    return self.async_create_entry(title=f"Kasa EC70 {host}", data={
                        CONF_HOST: host,
                        CONF_EMAIL: user_input[CONF_EMAIL].strip(),
                        CONF_PASSWORD: user_input[CONF_PASSWORD],
                        CONF_AUTH_MODE: mode,
                        CONF_FOLDER: folder,
                        CONF_MAC: self._discovered["mac"],
                    })
        defaults = user_input or {}
        return self.async_show_form(
            step_id="discovery_confirm",
            data_schema=vol.Schema({
                vol.Required(CONF_EMAIL, default=defaults.get(CONF_EMAIL, "")): str,
                vol.Required(CONF_PASSWORD): selector.TextSelector(
                    selector.TextSelectorConfig(type=selector.TextSelectorType.PASSWORD)),
                vol.Required(CONF_FOLDER, default=defaults.get(
                    CONF_FOLDER, f"/media/kasa_ec70/{host.replace('.', '_')}")): str,
            }),
            description_placeholders={"host": host},
            errors=errors,
        )

    async def async_step_reconfigure(
        self, user_input: dict[str, Any] | None = None
    ) -> ConfigFlowResult:
        """Change the camera's address or the Kasa sign-in, keeping everything else."""
        entry = self._get_reconfigure_entry()
        errors: dict[str, str] = {}
        if user_input is not None:
            host = user_input[CONF_HOST].strip()
            port = entry.data.get("port", PORT)
            if host != entry.data[CONF_HOST] and any(
                e.data.get(CONF_HOST) == host or e.unique_id == host
                for e in self.hass.config_entries.async_entries(DOMAIN)
                if e.entry_id != entry.entry_id
            ):
                return self.async_abort(reason="already_configured")
            try:
                mode = await _validate(self.hass, host, user_input[CONF_EMAIL],
                                       user_input[CONF_PASSWORD], port)
            except KasaAuthError:
                errors["base"] = "invalid_auth"
            except KasaStreamError:
                errors["base"] = "cannot_connect"
            else:
                return self.async_update_reload_and_abort(
                    entry,
                    title=f"Kasa EC70 {host}" if entry.title == f"Kasa EC70 {entry.data[CONF_HOST]}" else entry.title,
                    data_updates={
                        CONF_HOST: host,
                        CONF_EMAIL: user_input[CONF_EMAIL].strip(),
                        CONF_PASSWORD: user_input[CONF_PASSWORD],
                        CONF_AUTH_MODE: mode,
                    },
                )
        return self.async_show_form(
            step_id="reconfigure",
            data_schema=vol.Schema({
                vol.Required(CONF_HOST, default=entry.data[CONF_HOST]): str,
                vol.Required(CONF_EMAIL, default=entry.data.get(CONF_EMAIL, "")): str,
                vol.Required(CONF_PASSWORD): selector.TextSelector(
                    selector.TextSelectorConfig(type=selector.TextSelectorType.PASSWORD)),
            }),
            errors=errors,
        )

    async def async_step_reauth(self, entry_data: dict[str, Any]) -> ConfigFlowResult:
        return await self.async_step_reauth_confirm()

    async def async_step_reauth_confirm(
        self, user_input: dict[str, Any] | None = None
    ) -> ConfigFlowResult:
        entry = self._get_reauth_entry()
        errors: dict[str, str] = {}
        if user_input is not None:
            try:
                mode = await _validate(self.hass, entry.data[CONF_HOST], user_input[CONF_EMAIL],
                                       user_input[CONF_PASSWORD], entry.data.get("port", PORT))
            except KasaAuthError:
                errors["base"] = "invalid_auth"
            except KasaStreamError:
                errors["base"] = "cannot_connect"
            else:
                return self.async_update_reload_and_abort(entry, data_updates={
                    CONF_EMAIL: user_input[CONF_EMAIL].strip(),
                    CONF_PASSWORD: user_input[CONF_PASSWORD],
                    CONF_AUTH_MODE: mode,
                })
        return self.async_show_form(
            step_id="reauth_confirm",
            data_schema=vol.Schema({
                vol.Required(CONF_EMAIL, default=entry.data.get(CONF_EMAIL, "")): str,
                vol.Required(CONF_PASSWORD): selector.TextSelector(
                    selector.TextSelectorConfig(type=selector.TextSelectorType.PASSWORD)),
            }),
            errors=errors,
        )

    @staticmethod
    @callback
    def async_get_options_flow(config_entry: ConfigEntry) -> OptionsFlow:
        return EC70OptionsFlow()


def _num(minimum: float, maximum: float, step: float, unit: str,
         mode=selector.NumberSelectorMode.BOX) -> selector.NumberSelector:
    return selector.NumberSelector(selector.NumberSelectorConfig(
        min=minimum, max=maximum, step=step, unit_of_measurement=unit, mode=mode))


def _field_selectors(notify_services: list[str]) -> dict[str, Any]:
    return {
        CONF_FOLDER: selector.TextSelector(),
        CONF_MAX_TOTAL_MIN: _num(1, 10080, 1, "min"),
        CONF_MAX_AGE_H: _num(0, 8760, 1, "h"),
        CONF_SENSITIVITY: _num(0.2, 30, 0.1, "%", selector.NumberSelectorMode.SLIDER),
        CONF_MOTION_FPS: _num(0.5, 10, 0.5, "checks/s"),
        CONF_IGNORE_AREAS: selector.TextSelector(selector.TextSelectorConfig(multiline=True)),
        CONF_KEYFRAMES_ONLY: selector.BooleanSelector(),
        CONF_PRE_ROLL: _num(0, 30, 1, "s"),
        CONF_POST_ROLL: _num(2, 300, 1, "s"),
        CONF_MAX_CLIP: _num(30, 1800, 10, "s"),
        CONF_AUDIO: selector.BooleanSelector(),
        CONF_NOTIFY_ENABLED: selector.BooleanSelector(),
        CONF_NOTIFY_SERVICE: selector.SelectSelector(
            selector.SelectSelectorConfig(options=notify_services, custom_value=True)),
        CONF_NOTIFY_ON: selector.SelectSelector(selector.SelectSelectorConfig(
            options=NOTIFY_CHOICES, multiple=True, translation_key="notify_on")),
        CONF_NOTIFY_COOLDOWN: _num(0, 3600, 1, "s"),
        CONF_NOTIFY_ACTIONS: selector.BooleanSelector(),
        CONF_MODE_PRESENCE: selector.EntitySelector(selector.EntitySelectorConfig(
            domain=["person", "device_tracker", "zone", "group", "binary_sensor",
                    "input_boolean"], multiple=True)),
        CONF_NIGHT_START: selector.TimeSelector(),
        CONF_NIGHT_END: selector.TimeSelector(),
        **{mode_key(m, k): selector.BooleanSelector()
           for m in PROFILE_MODES for k in ("notify", "record")},
        CONF_EVENTLOG_ENABLED: selector.BooleanSelector(),
        CONF_EVENTLOG_FOLDER: selector.TextSelector(),
        CONF_EVENTLOG_KEEP_DAYS: _num(1, 365, 1, "d"),
    }


INT_OPTIONS = (CONF_PRE_ROLL, CONF_POST_ROLL, CONF_MAX_CLIP, CONF_MAX_TOTAL_MIN, CONF_MAX_AGE_H,
               CONF_NOTIFY_COOLDOWN, CONF_EVENTLOG_KEEP_DAYS)
# Kept from the current options: set by entities, not on the form.
INTERNAL_OPTIONS = (CONF_MODE, CONF_NOTIFY_PAUSED_UNTIL)


class EC70OptionsFlow(OptionsFlow):
    """All settings, grouped into sections."""

    async def async_step_init(self, user_input: dict[str, Any] | None = None) -> ConfigFlowResult:
        errors: dict[str, str] = {}
        placeholders: dict[str, str] = {"area_error": ""}
        current = {
            **DEFAULTS,
            CONF_FOLDER: self.config_entry.data[CONF_FOLDER],
            **self.config_entry.options,
        }
        if user_input is not None:
            flat: dict[str, Any] = {}
            for values in user_input.values():
                if isinstance(values, dict):
                    flat.update(values)
            folder = str(flat.get(CONF_FOLDER, current[CONF_FOLDER])).strip()
            if folder != current[CONF_FOLDER]:
                if _folder_in_use(self.hass, folder, ignore=self.config_entry.entry_id):
                    errors["base"] = "folder_in_use"
                else:
                    try:
                        await self.hass.async_add_executor_job(_check_folder, folder)
                    except (OSError, ValueError):
                        errors["base"] = "folder_not_writable"
            areas_text = str(flat.get(CONF_IGNORE_AREAS) or "").strip()
            try:
                flat[CONF_IGNORE_AREAS] = format_areas(parse_areas(areas_text))
            except ValueError as err:
                errors["base"] = "invalid_areas"
                placeholders["area_error"] = str(err)
            log_folder = str(flat.get(CONF_EVENTLOG_FOLDER) or "").strip()
            flat[CONF_EVENTLOG_FOLDER] = log_folder
            if flat.get(CONF_EVENTLOG_ENABLED):
                try:
                    await self.hass.async_add_executor_job(_check_folder, log_folder)
                except (OSError, ValueError):
                    errors["base"] = "log_folder_not_writable"
            if not errors:
                flat[CONF_FOLDER] = folder
                for key in INT_OPTIONS:
                    if key in flat:
                        flat[key] = int(flat[key])
                flat[CONF_NOTIFY_SERVICE] = (flat.get(CONF_NOTIFY_SERVICE) or "").strip()
                flat.setdefault(CONF_NOTIFY_ON, [])
                for key in INTERNAL_OPTIONS:
                    if key in self.config_entry.options:
                        flat[key] = self.config_entry.options[key]
                return self.async_create_entry(data=flat)
            current.update(flat)

        notify_services = sorted(
            f"notify.{name}" for name in self.hass.services.async_services_for_domain("notify")
        )
        selectors = _field_selectors(notify_services)
        schema: dict[Any, Any] = {}
        for name, keys in OPTION_SECTIONS.items():
            fields: dict[Any, Any] = {}
            for key in keys:
                if key == CONF_NOTIFY_SERVICE:
                    marker = vol.Optional(key, description={"suggested_value": current.get(key) or None})
                else:
                    marker = vol.Required(key, default=current[key])
                fields[marker] = selectors[key]
            schema[vol.Required(name)] = section(
                vol.Schema(fields), {"collapsed": name in ("modes", "logging")})
        return self.async_show_form(step_id="init", data_schema=vol.Schema(schema), errors=errors,
                                    description_placeholders=placeholders)
