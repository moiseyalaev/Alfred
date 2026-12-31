"""One device of every kind that Alfred controls, and a say in how each one listens.

virtual_devices.set_mode, for all of them:
  now      it does what it is told at once
  late     it reports nothing for `seconds`, then the end, like a room of Hue lights
  moving   it reports at once that it is on its way, and the end after `seconds`, like blinds or a lock
  never    it takes every command and does nothing, like a device without power
  refuses  Home Assistant answers with an error

Not in configuration.yaml: `Sandbox(every_device=True)` adds it, with a group of its two lamps.
"""
from homeassistant.components.alarm_control_panel import AlarmControlPanelEntity, AlarmControlPanelEntityFeature, AlarmControlPanelState
from homeassistant.components.climate import ClimateEntity, ClimateEntityFeature, HVACMode
from homeassistant.components.cover import CoverDeviceClass, CoverEntity, CoverEntityFeature
from homeassistant.components.fan import FanEntity, FanEntityFeature
from homeassistant.components.humidifier import HumidifierEntity
from homeassistant.components.lawn_mower import LawnMowerActivity, LawnMowerEntity, LawnMowerEntityFeature
from homeassistant.components.light import ATTR_BRIGHTNESS, ColorMode, LightEntity
from homeassistant.components.lock import LockEntity
from homeassistant.components.media_player import MediaPlayerEntity, MediaPlayerEntityFeature, MediaPlayerState
from homeassistant.components.siren import SirenEntity, SirenEntityFeature
from homeassistant.components.switch import SwitchEntity
from homeassistant.components.vacuum import StateVacuumEntity, VacuumActivity, VacuumEntityFeature
from homeassistant.components.valve import ValveEntity, ValveEntityFeature
from homeassistant.components.water_heater import WaterHeaterEntity, WaterHeaterEntityFeature
from homeassistant.exceptions import HomeAssistantError
from homeassistant.helpers.entity_component import DATA_INSTANCES
from homeassistant.helpers.event import async_call_later

DOMAIN = "virtual_devices"


async def async_setup(hass, config):
    hass.data[DOMAIN] = {"mode": "now", "seconds": 0}

    async def set_mode(call):
        hass.data[DOMAIN] = {"mode": call.data["mode"], "seconds": call.data.get("seconds", 0)}

    async def put_back(call):
        hass.data[DOMAIN] = {"mode": "now", "seconds": 0}
        for device in [*devices.values(), spotlight]:
            device.put_back()

    hass.services.async_register(DOMAIN, "set_mode", set_mode)
    hass.services.async_register(DOMAIN, "put_back", put_back)
    spotlight = Spotlight()
    devices = {
        "light": Lamp(), "switch": Pump(), "fan": Fan(), "humidifier": Humidifier(), "lock": Lock(),
        "cover": Blind(), "valve": Valve(), "climate": Radiator(), "media_player": Speaker(), "vacuum": Vacuum(),
        "alarm_control_panel": Alarm(), "siren": Siren(), "lawn_mower": Mower(), "water_heater": Boiler(),
    }
    for domain, device in [*devices.items(), ("light", spotlight)]:
        await hass.data[DATA_INSTANCES][domain].async_add_entities([device])
    return True


class Virtual:
    """`_attr_` values that follow a command the way the mode says."""

    _attr_should_poll = False

    def __init__(self):
        self._attr_name = f"Test {type(self).__name__}"
        self._attr_unique_id = f"test_{type(self).__name__.lower()}"
        self._before = {}
        self._waiting = None

    def put_back(self):
        if self._waiting:
            self._waiting()
            self._waiting = None
        self._set(self._before)

    def _set(self, values):
        for key, value in values.items():
            name = f"_attr_{key}"
            self._before.setdefault(key, getattr(self, name, None))
            setattr(self, name, value)
        self.async_write_ha_state()

    async def _go(self, on_the_way=None, **end):
        now = self.hass.data[DOMAIN]
        if now["mode"] == "refuses":
            raise HomeAssistantError("The device said no")
        if now["mode"] == "never":
            return
        if now["mode"] == "now":
            self._set(end)
            return
        if self._waiting:
            self._waiting()
        if now["mode"] == "moving" and on_the_way:
            self._set(on_the_way)

        async def arrive(_):
            self._waiting = None
            self._set(end)
        self._waiting = async_call_later(self.hass, now["seconds"], arrive)


class OnOff(Virtual):
    # Each one sets _attr_is_on itself: Home Assistant only notices changes to what is set there

    async def async_turn_on(self, **kwargs):
        await self._go(is_on=True)

    async def async_turn_off(self, **kwargs):
        await self._go(is_on=False)


class Lamp(OnOff, LightEntity):
    _attr_is_on = False
    _attr_supported_color_modes = {ColorMode.BRIGHTNESS}
    _attr_color_mode = ColorMode.BRIGHTNESS
    _attr_brightness = 255

    async def async_turn_on(self, **kwargs):
        await self._go(is_on=True, brightness=kwargs.get(ATTR_BRIGHTNESS, self._attr_brightness))


class Spotlight(Lamp):
    """Another lamp for the group, light.test_room."""


class Pump(OnOff, SwitchEntity):
    _attr_is_on = False


class Fan(OnOff, FanEntity):
    _attr_supported_features = FanEntityFeature.TURN_ON | FanEntityFeature.TURN_OFF | FanEntityFeature.SET_SPEED
    _attr_percentage = 0

    async def async_turn_on(self, percentage=None, preset_mode=None, **kwargs):
        await self._go(is_on=True, percentage=percentage or 50)

    async def async_turn_off(self, **kwargs):
        await self._go(is_on=False, percentage=0)

    async def async_set_percentage(self, percentage):
        await self._go(is_on=percentage > 0, percentage=percentage)


class Humidifier(OnOff, HumidifierEntity):
    _attr_is_on = False
    _attr_target_humidity = 40

    async def async_set_humidity(self, humidity):
        await self._go(target_humidity=humidity)


class Siren(OnOff, SirenEntity):
    _attr_is_on = False
    _attr_supported_features = SirenEntityFeature.TURN_ON | SirenEntityFeature.TURN_OFF


class Lock(Virtual, LockEntity):
    _attr_is_locked = False

    async def async_lock(self, **kwargs):
        await self._go({"is_locking": True}, is_locked=True, is_locking=False)

    async def async_unlock(self, **kwargs):
        await self._go({"is_unlocking": True}, is_locked=False, is_unlocking=False)


class Blind(Virtual, CoverEntity):
    _attr_device_class = CoverDeviceClass.BLIND
    _attr_supported_features = CoverEntityFeature.OPEN | CoverEntityFeature.CLOSE | CoverEntityFeature.SET_POSITION
    _attr_current_cover_position = 100
    _attr_is_closed = False

    async def async_open_cover(self, **kwargs):
        await self.async_set_cover_position(position=100)

    async def async_close_cover(self, **kwargs):
        await self.async_set_cover_position(position=0)

    async def async_set_cover_position(self, **kwargs):
        position = kwargs["position"]
        way = "is_opening" if position > self._attr_current_cover_position else "is_closing"
        await self._go({way: True}, is_opening=False, is_closing=False,
                       current_cover_position=position, is_closed=position == 0)


class Valve(Virtual, ValveEntity):
    _attr_reports_position = False
    _attr_supported_features = ValveEntityFeature.OPEN | ValveEntityFeature.CLOSE
    _attr_is_closed = False

    async def async_open_valve(self):
        await self._go({"is_opening": True}, is_opening=False, is_closed=False)

    async def async_close_valve(self):
        await self._go({"is_closing": True}, is_closing=False, is_closed=True)


class Radiator(Virtual, ClimateEntity):
    _attr_hvac_modes = [HVACMode.OFF, HVACMode.HEAT]
    _attr_hvac_mode = HVACMode.OFF
    _attr_temperature_unit = "°C"
    _attr_current_temperature = 19
    _attr_target_temperature = 20
    _attr_supported_features = (ClimateEntityFeature.TARGET_TEMPERATURE | ClimateEntityFeature.TURN_ON
                                | ClimateEntityFeature.TURN_OFF)

    async def async_set_hvac_mode(self, hvac_mode):
        await self._go(hvac_mode=hvac_mode)

    async def async_turn_on(self):
        await self._go(hvac_mode=HVACMode.HEAT)

    async def async_turn_off(self):
        await self._go(hvac_mode=HVACMode.OFF)

    async def async_set_temperature(self, **kwargs):
        await self._go(target_temperature=kwargs["temperature"])


class Speaker(Virtual, MediaPlayerEntity):
    _attr_state = MediaPlayerState.OFF
    _attr_volume_level = 0.2
    _attr_supported_features = (
        MediaPlayerEntityFeature.TURN_ON | MediaPlayerEntityFeature.TURN_OFF | MediaPlayerEntityFeature.PLAY
        | MediaPlayerEntityFeature.PAUSE | MediaPlayerEntityFeature.VOLUME_SET)

    async def async_turn_on(self):
        await self._go(state=MediaPlayerState.IDLE)

    async def async_turn_off(self):
        await self._go(state=MediaPlayerState.OFF)

    async def async_media_play(self):
        await self._go(state=MediaPlayerState.PLAYING)

    async def async_media_pause(self):
        await self._go(state=MediaPlayerState.PAUSED)

    async def async_set_volume_level(self, volume):
        await self._go(volume_level=volume)


class Vacuum(Virtual, StateVacuumEntity):
    _attr_activity = VacuumActivity.DOCKED
    _attr_supported_features = VacuumEntityFeature.START | VacuumEntityFeature.RETURN_HOME | VacuumEntityFeature.STATE

    async def async_start(self):
        await self._go(activity=VacuumActivity.CLEANING)

    async def async_return_to_base(self, **kwargs):
        await self._go({"activity": VacuumActivity.RETURNING}, activity=VacuumActivity.DOCKED)


class Mower(Virtual, LawnMowerEntity):
    _attr_activity = LawnMowerActivity.DOCKED
    _attr_supported_features = LawnMowerEntityFeature.START_MOWING | LawnMowerEntityFeature.DOCK

    async def async_start_mowing(self):
        await self._go(activity=LawnMowerActivity.MOWING)

    async def async_dock(self):
        await self._go({"activity": LawnMowerActivity.RETURNING}, activity=LawnMowerActivity.DOCKED)


class Alarm(Virtual, AlarmControlPanelEntity):
    _attr_code_arm_required = False
    _attr_alarm_state = AlarmControlPanelState.DISARMED
    _attr_supported_features = AlarmControlPanelEntityFeature.ARM_HOME | AlarmControlPanelEntityFeature.ARM_AWAY

    async def async_alarm_arm_home(self, code=None):
        await self._go({"alarm_state": AlarmControlPanelState.ARMING}, alarm_state=AlarmControlPanelState.ARMED_HOME)

    async def async_alarm_arm_away(self, code=None):
        await self._go({"alarm_state": AlarmControlPanelState.ARMING}, alarm_state=AlarmControlPanelState.ARMED_AWAY)

    async def async_alarm_disarm(self, code=None):
        await self._go(alarm_state=AlarmControlPanelState.DISARMED)


class Boiler(Virtual, WaterHeaterEntity):
    _attr_operation_list = ["off", "eco"]
    _attr_current_operation = "eco"
    _attr_temperature_unit = "°C"
    _attr_target_temperature = 50
    _attr_supported_features = WaterHeaterEntityFeature.TARGET_TEMPERATURE | WaterHeaterEntityFeature.OPERATION_MODE

    async def async_set_temperature(self, **kwargs):
        await self._go(target_temperature=kwargs["temperature"])

    async def async_set_operation_mode(self, operation_mode):
        await self._go(current_operation=operation_mode)
