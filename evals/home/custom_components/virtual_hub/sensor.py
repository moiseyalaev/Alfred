from homeassistant.components.sensor import SensorEntity
from homeassistant.helpers.device_registry import DeviceInfo

from . import DOMAIN


async def async_setup_entry(hass, entry, async_add_entities):
    async_add_entities([Signal(entry)])


class Signal(SensorEntity):
    _attr_has_entity_name = True
    _attr_name = "Signal"
    _attr_native_value = 100

    def __init__(self, entry):
        self._attr_unique_id = f"{entry.data['host']}-signal"
        self._attr_device_info = DeviceInfo(
            identifiers={(DOMAIN, entry.data["host"])}, name="Greenhouse Hub", manufacturer="Virtual")
