"""Lets Home Assistant's voice assistant, Assist, pass what someone says on to the Alfred app.

Alfred connects to Home Assistant, never the other way round, so he needs no open port and there is
no address or password to set up. He sends `alfred/listen` over the WebSocket API that he uses for
everything else, gets each question as an event, and sends the reply with `alfred/answer`.
"""
from homeassistant.const import Platform
from homeassistant.helpers import config_validation as cv

from .const import DOMAIN
from .listeners import Listeners, async_register_commands

CONFIG_SCHEMA = cv.config_entry_only_config_schema(DOMAIN)
PLATFORMS = [Platform.CONVERSATION]


async def async_setup(hass, config):
    hass.data[DOMAIN] = Listeners()
    async_register_commands(hass)
    return True


async def async_setup_entry(hass, entry):
    await hass.config_entries.async_forward_entry_setups(entry, PLATFORMS)
    return True


async def async_unload_entry(hass, entry):
    return await hass.config_entries.async_unload_platforms(entry, PLATFORMS)
