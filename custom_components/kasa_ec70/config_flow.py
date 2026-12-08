"""Config and options flow for the Kasa EC70 recorder."""

from __future__ import annotations

import logging
from pathlib import Path
from typing import Any

import voluptuous as vol

from homeassistant.config_entries import ConfigEntry, ConfigFlow, ConfigFlowResult, OptionsFlow
from homeassistant.const import CONF_HOST, CONF_PASSWORD
from homeassistant.core import HomeAssistant, callback
from homeassistant.helpers import selector

from .const import (
    CONF_AUDIO,
    CONF_AUTH_MODE,
    CONF_EMAIL,
    CONF_FOLDER,
    CONF_KEYFRAMES_ONLY,
    CONF_MAX_AGE_H,
    CONF_MAX_CLIP,
    CONF_MAX_TOTAL_MIN,
    CONF_MOTION_FPS,
    CONF_POST_ROLL,
    CONF_PRE_ROLL,
    CONF_SENSITIVITY,
    DEFAULTS,
    DOMAIN,
)
from .kasa_stream import PORT, KasaAuthError, KasaStreamError, make_ssl_context, probe

_LOGGER = logging.getLogger(__name__)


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


class EC70OptionsFlow(OptionsFlow):
    """Recording and motion settings."""

    async def async_step_init(self, user_input: dict[str, Any] | None = None) -> ConfigFlowResult:
        errors: dict[str, str] = {}
        current_folder = self.config_entry.options.get(
            CONF_FOLDER, self.config_entry.data[CONF_FOLDER])
        if user_input is not None:
            folder = user_input[CONF_FOLDER].strip()
            if _folder_in_use(self.hass, folder, ignore=self.config_entry.entry_id):
                errors[CONF_FOLDER] = "folder_in_use"
            else:
                try:
                    await self.hass.async_add_executor_job(_check_folder, folder)
                except (OSError, ValueError):
                    errors[CONF_FOLDER] = "folder_not_writable"
            if not errors:
                user_input[CONF_FOLDER] = folder
                for key in (CONF_PRE_ROLL, CONF_POST_ROLL, CONF_MAX_CLIP,
                            CONF_MAX_TOTAL_MIN, CONF_MAX_AGE_H):
                    user_input[key] = int(user_input[key])
                return self.async_create_entry(data=user_input)

        o = {**DEFAULTS, **self.config_entry.options, CONF_FOLDER: current_folder}
        schema = vol.Schema({
            vol.Required(CONF_FOLDER, default=o[CONF_FOLDER]): str,
            vol.Required(CONF_MAX_TOTAL_MIN, default=o[CONF_MAX_TOTAL_MIN]): _num(1, 10080, 1, "min"),
            vol.Required(CONF_MAX_AGE_H, default=o[CONF_MAX_AGE_H]): _num(0, 8760, 1, "h"),
            vol.Required(CONF_SENSITIVITY, default=o[CONF_SENSITIVITY]): _num(
                0.2, 30, 0.1, "%", selector.NumberSelectorMode.SLIDER),
            vol.Required(CONF_PRE_ROLL, default=o[CONF_PRE_ROLL]): _num(0, 30, 1, "s"),
            vol.Required(CONF_POST_ROLL, default=o[CONF_POST_ROLL]): _num(2, 300, 1, "s"),
            vol.Required(CONF_MAX_CLIP, default=o[CONF_MAX_CLIP]): _num(30, 1800, 10, "s"),
            vol.Required(CONF_MOTION_FPS, default=o[CONF_MOTION_FPS]): _num(0.5, 10, 0.5, "fps"),
            vol.Required(CONF_AUDIO, default=o[CONF_AUDIO]): bool,
            vol.Required(CONF_KEYFRAMES_ONLY, default=o[CONF_KEYFRAMES_ONLY]): bool,
        })
        return self.async_show_form(step_id="init", data_schema=schema, errors=errors)
