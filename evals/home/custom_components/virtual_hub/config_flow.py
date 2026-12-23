import voluptuous as vol
from homeassistant.config_entries import ConfigFlow

from . import DOMAIN, PASSWORD


class VirtualHubFlow(ConfigFlow, domain=DOMAIN):
    _host = None

    async def async_step_user(self, user_input=None):
        errors = {}
        if user_input is not None:
            if user_input["password"] == PASSWORD:
                await self.async_set_unique_id(user_input["host"])
                self._abort_if_unique_id_configured()
                return self.async_create_entry(title="Greenhouse Hub", data=user_input)
            errors["base"] = "invalid_auth"
        schema = vol.Schema({vol.Required("host", default=self._host or vol.UNDEFINED): str, vol.Required("password"): str})
        return self.async_show_form(step_id="user", data_schema=schema, errors=errors)

    async def async_step_integration_discovery(self, discovery_info):
        self._host = discovery_info["host"]
        await self.async_set_unique_id(self._host)
        self._abort_if_unique_id_configured()
        self.context["title_placeholders"] = {"name": "Greenhouse Hub"}
        return await self.async_step_user()

    async def async_step_reauth(self, entry_data):
        return await self.async_step_reauth_confirm()

    async def async_step_reauth_confirm(self, user_input=None):
        errors = {}
        if user_input is not None:
            if user_input["password"] == PASSWORD:
                entry = self._get_reauth_entry()
                return self.async_update_reload_and_abort(entry, data={**entry.data, **user_input})
            errors["base"] = "invalid_auth"
        return self.async_show_form(
            step_id="reauth_confirm", data_schema=vol.Schema({vol.Required("password"): str}), errors=errors)
