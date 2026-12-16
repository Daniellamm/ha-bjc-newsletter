"""Configure the BJC calendar without third-party service credentials."""

from __future__ import annotations

import voluptuous as vol
from homeassistant import config_entries
from homeassistant.core import callback

from .const import DOMAIN, INCLUDE_EVENTS, NAME


def _schema(options):
    return vol.Schema({
        vol.Optional(INCLUDE_EVENTS, default=options.get(INCLUDE_EVENTS, True)): bool,
    })


class BJCNewsletterConfigFlow(config_entries.ConfigFlow, domain=DOMAIN):
    VERSION = 1

    async def async_step_user(self, user_input=None):
        if user_input is not None:
            await self.async_set_unique_id(DOMAIN)
            self._abort_if_unique_id_configured()
            return self.async_create_entry(title=NAME, data={}, options=user_input)
        return self.async_show_form(step_id="user", data_schema=_schema({}))

    @staticmethod
    @callback
    def async_get_options_flow(config_entry):
        return BJCNewsletterOptionsFlow()


class BJCNewsletterOptionsFlow(config_entries.OptionsFlow):
    async def async_step_init(self, user_input=None):
        if user_input is not None:
            # Preserve legacy settings for code rollback, but never use them as cache keys.
            options = {**self.config_entry.options, **user_input}
            return self.async_create_entry(title="", data=options)
        return self.async_show_form(
            step_id="init", data_schema=_schema(self.config_entry.options)
        )
