"""Config flow and options flow for HA Print Hub.

The config flow adds a printer. The options flow manages the scan destinations
(folder, e-mail, FTP, SFTP) saved with that printer.
"""

from __future__ import annotations

from typing import Any

import voluptuous as vol

from homeassistant.config_entries import ConfigEntry, ConfigFlow, ConfigFlowResult, OptionsFlow
from homeassistant.core import callback
from homeassistant.helpers.aiohttp_client import async_get_clientsession
from homeassistant.helpers.selector import (
    SelectSelector,
    SelectSelectorConfig,
    SelectSelectorMode,
    TextSelector,
    TextSelectorConfig,
    TextSelectorType,
)

from .const import (
    CONF_HOST,
    CONF_PASSWORD,
    CONF_PORT,
    CONF_SSL,
    CONF_USERNAME,
    CONF_VERIFY_SSL,
    DEFAULT_PORT,
    DEFAULT_SSL,
    DEFAULT_VERIFY_SSL,
    DOMAIN,
    OPTION_ADMIN_ONLY,
    OPTION_SCAN_PORT,
    OPTION_SCAN_SSL,
    OPTION_VIRTUAL_BIND,
    OPTION_VIRTUAL_ENABLED,
    OPTION_VIRTUAL_NETWORKS,
    OPTION_VIRTUAL_PORT,
)
from .destination_config import DESTINATION_TYPES, valid_destination_name
from .options_logic import (
    FIELD_SPECS,
    OPTION_KEY,
    add_destination,
    form_defaults,
    get_destinations,
    prepare,
    prepare_settings,
    remove_destination,
    select_options,
    settings_values,
    summary,
    update_destination,
)
from .validation import async_validate, unique_id
from .virtual_settings import prepare_virtual, virtual_values


def _schema(defaults: dict[str, Any]) -> vol.Schema:
    return vol.Schema(
        {
            vol.Required(CONF_HOST, default=defaults.get(CONF_HOST, "")): str,
            vol.Required(CONF_PORT, default=defaults.get(CONF_PORT, DEFAULT_PORT)): int,
            vol.Required(CONF_SSL, default=defaults.get(CONF_SSL, DEFAULT_SSL)): bool,
            vol.Required(CONF_VERIFY_SSL, default=defaults.get(CONF_VERIFY_SSL, DEFAULT_VERIFY_SSL)): bool,
            vol.Optional(CONF_USERNAME, default=defaults.get(CONF_USERNAME, "")): str,
            vol.Optional(CONF_PASSWORD, default=defaults.get(CONF_PASSWORD, "")): TextSelector(
                TextSelectorConfig(type=TextSelectorType.PASSWORD)
            ),
        }
    )


class PrintHubConfigFlow(ConfigFlow, domain=DOMAIN):
    """Ask for the printer address, check it, create the entry."""

    VERSION = 1

    @staticmethod
    @callback
    def async_get_options_flow(config_entry: ConfigEntry) -> OptionsFlow:
        """The options screen manages the scan destinations."""
        return PrintHubOptionsFlow()

    async def async_step_user(self, user_input: dict[str, Any] | None = None) -> ConfigFlowResult:
        """Handle the first and only step."""
        errors: dict[str, str] = {}
        if user_input is not None:
            await self.async_set_unique_id(unique_id(user_input))
            self._abort_if_unique_id_configured()

            session = async_get_clientsession(self.hass, verify_ssl=user_input[CONF_VERIFY_SSL])
            info, error = await async_validate(session, user_input)
            if error is None and info is not None:
                title = info.model or user_input[CONF_HOST].strip()
                return self.async_create_entry(title=title, data=user_input)
            errors["base"] = error or "unknown"

        return self.async_show_form(
            step_id="user",
            data_schema=_schema(user_input or {}),
            errors=errors,
        )


def _destination_schema(kind: str, values: dict[str, Any]) -> vol.Schema:
    """The form for one destination type, built from the field list."""
    fields: dict[Any, Any] = {}
    for field, ftype, required, default in FIELD_SPECS[kind]:
        value = values.get(field, default)
        marker = vol.Required if required else vol.Optional
        if ftype == "secret":
            # Never pre-filled with a stored secret (only with a file: reference).
            fields[vol.Optional(field, default=values.get(field, ""))] = TextSelector(
                TextSelectorConfig(type=TextSelectorType.PASSWORD)
            )
        elif ftype == "bool":
            fields[marker(field, default=bool(value))] = bool
        elif ftype == "int":
            fields[marker(field, default=int(value) if str(value).isdigit() else default)] = int
        elif ftype.startswith("select:"):
            fields[marker(field, default=value)] = vol.In(select_options(ftype))
        else:
            fields[marker(field, default=value if value is not None else "")] = str
    return vol.Schema(fields)


class PrintHubOptionsFlow(OptionsFlow):
    """Add, edit and remove scan destinations."""

    def __init__(self) -> None:
        self._kind: str | None = None
        self._name: str | None = None  # the destination being added or edited
        self._editing = False

    # -- helpers ---------------------------------------------------------
    def _destinations(self) -> dict[str, dict[str, Any]]:
        return get_destinations(dict(self.config_entry.options))

    def _save(self, destinations: dict[str, dict[str, Any]]) -> ConfigFlowResult:
        return self.async_create_entry(data={**self.config_entry.options, OPTION_KEY: destinations})

    # -- menu ------------------------------------------------------------
    async def async_step_init(self, user_input: dict[str, Any] | None = None) -> ConfigFlowResult:
        options = ["add_destination"]
        if self._destinations():
            options += ["edit_destination", "remove_destination"]
        options += ["settings", "virtual_printer"]
        return self.async_show_menu(step_id="init", menu_options=options)

    # -- the virtual printer ---------------------------------------------
    async def async_step_virtual_printer(self, user_input: dict[str, Any] | None = None) -> ConfigFlowResult:
        errors: dict[str, str] = {}
        values = virtual_values(dict(self.config_entry.options))
        if user_input is not None:
            saved, errors = prepare_virtual(user_input)
            if not errors:
                return self.async_create_entry(data={**self.config_entry.options, **saved})
            values = {**values, **user_input}
        schema = vol.Schema(
            {
                vol.Required(OPTION_VIRTUAL_ENABLED, default=bool(values[OPTION_VIRTUAL_ENABLED])): bool,
                vol.Optional(OPTION_VIRTUAL_BIND, default=str(values[OPTION_VIRTUAL_BIND])): str,
                vol.Required(OPTION_VIRTUAL_PORT, default=int(values[OPTION_VIRTUAL_PORT])): int,
                vol.Optional(OPTION_VIRTUAL_NETWORKS, default=str(values[OPTION_VIRTUAL_NETWORKS])): TextSelector(
                    TextSelectorConfig(multiline=True)
                ),
            }
        )
        return self.async_show_form(step_id="virtual_printer", data_schema=schema, errors=errors)

    # -- printer-wide settings -------------------------------------------
    async def async_step_settings(self, user_input: dict[str, Any] | None = None) -> ConfigFlowResult:
        errors: dict[str, str] = {}
        values = settings_values(dict(self.config_entry.options))
        if user_input is not None:
            saved, errors = prepare_settings(user_input)
            if not errors:
                return self.async_create_entry(data={**self.config_entry.options, **saved})
            values = {**values, **user_input}
        schema = vol.Schema(
            {
                vol.Required(OPTION_ADMIN_ONLY, default=bool(values[OPTION_ADMIN_ONLY])): bool,
                vol.Required(OPTION_SCAN_PORT, default=int(values[OPTION_SCAN_PORT])): int,
                vol.Required(OPTION_SCAN_SSL, default=bool(values[OPTION_SCAN_SSL])): bool,
            }
        )
        return self.async_show_form(step_id="settings", data_schema=schema, errors=errors)

    # -- add -------------------------------------------------------------
    async def async_step_add_destination(self, user_input: dict[str, Any] | None = None) -> ConfigFlowResult:
        errors: dict[str, str] = {}
        if user_input is not None:
            name = user_input["name"].strip()
            if not valid_destination_name(name):
                errors["name"] = "name_invalid"
            elif name in self._destinations():
                errors["name"] = "name_exists"
            else:
                self._name, self._kind, self._editing = name, user_input["type"], False
                return await self.async_step_destination()
        schema = vol.Schema(
            {
                vol.Required("name", default=(user_input or {}).get("name", "")): str,
                vol.Required("type", default=(user_input or {}).get("type", DESTINATION_TYPES[0])): SelectSelector(
                    SelectSelectorConfig(
                        options=list(DESTINATION_TYPES),
                        mode=SelectSelectorMode.DROPDOWN,
                        translation_key="destination_type",
                    )
                ),
            }
        )
        return self.async_show_form(step_id="add_destination", data_schema=schema, errors=errors)

    # -- edit ------------------------------------------------------------
    async def async_step_edit_destination(self, user_input: dict[str, Any] | None = None) -> ConfigFlowResult:
        destinations = self._destinations()
        if user_input is not None and user_input["name"] in destinations:
            self._name = user_input["name"]
            self._kind = destinations[self._name]["type"]
            self._editing = True
            return await self.async_step_destination()
        schema = vol.Schema(
            {vol.Required("name"): SelectSelector(SelectSelectorConfig(options=list(destinations), mode=SelectSelectorMode.DROPDOWN))}
        )
        return self.async_show_form(
            step_id="edit_destination",
            data_schema=schema,
            description_placeholders={"list": "\n".join(f"- {summary(n, c)}" for n, c in destinations.items())},
        )

    # -- the form shared by add and edit ---------------------------------
    async def async_step_destination(self, user_input: dict[str, Any] | None = None) -> ConfigFlowResult:
        assert self._kind is not None and self._name is not None
        destinations = self._destinations()
        existing = destinations.get(self._name) if self._editing else None
        errors: dict[str, str] = {}

        if user_input is not None:
            config, problems = prepare(self._kind, user_input, existing)
            if not problems:
                try:
                    if self._editing:
                        return self._save(update_destination(destinations, self._name, config))
                    return self._save(add_destination(destinations, self._name, config))
                except ValueError as err:  # the destination changed while the form was open
                    errors = {"base": str(err)}
            else:
                errors = problems

        # Secrets typed by the user are not sent back to the browser on a redisplay.
        values = form_defaults(dict(user_input)) if user_input is not None else (form_defaults(existing) if existing else {})
        return self.async_show_form(
            step_id="destination",
            data_schema=_destination_schema(self._kind, values),
            errors=errors,
            description_placeholders={"name": self._name, "type": self._kind},
        )

    # -- remove ----------------------------------------------------------
    async def async_step_remove_destination(self, user_input: dict[str, Any] | None = None) -> ConfigFlowResult:
        destinations = self._destinations()
        if user_input is not None and user_input["name"] in destinations:
            return self._save(remove_destination(destinations, user_input["name"]))
        schema = vol.Schema(
            {vol.Required("name"): SelectSelector(SelectSelectorConfig(options=list(destinations), mode=SelectSelectorMode.DROPDOWN))}
        )
        return self.async_show_form(step_id="remove_destination", data_schema=schema)
