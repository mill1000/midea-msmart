from __future__ import annotations

import logging
from enum import Flag, auto
from typing import Any, Optional, Union, cast

from msmart.base_device import Device
from msmart.const import DeviceType
from msmart.frame import InvalidFrameException
from msmart.utils import CapabilityManager, MideaIntEnum, deprecated

from .command import (CapabilitiesResponse, Command, GetCapabilitiesCommand,
                      GetGroupDataCommand, GetPropertiesCommand,
                      GetStateCommand, Group1Response, Group2Response,
                      Group4Response, Group5Response, Group7Response,
                      Group11Response, InvalidResponseException,
                      PropertiesResponse, PropertyId, Response,
                      SetFollowMeTemperatureCommand, SetPropertiesCommand,
                      SetStateCommand, StateResponse, ToggleDisplayCommand)

_LOGGER = logging.getLogger(__name__)


class AirConditioner(Device):

    class FanSpeed(MideaIntEnum):
        AUTO = 102
        MAX = 100
        HIGH = 80
        MEDIUM = 60
        LOW = 40
        SILENT = 20
        MIN = 1

        DEFAULT = AUTO

    class OperationalMode(MideaIntEnum):
        AUTO = 1
        COOL = 2
        DRY = 3
        HEAT = 4
        FAN_ONLY = 5
        SMART_DRY = 6

        DEFAULT = FAN_ONLY

    class SwingMode(MideaIntEnum):
        OFF = 0x0
        VERTICAL = 0xC
        HORIZONTAL = 0x3
        BOTH = 0xF

        DEFAULT = OFF

    class SwingAngle(MideaIntEnum):
        OFF = 0
        POS_1 = 1
        POS_2 = 25
        POS_3 = 50
        POS_4 = 75
        POS_5 = 100

        DEFAULT = OFF

    class CascadeMode(MideaIntEnum):
        OFF = 0
        UP = 1
        DOWN = 2

        DEFAULT = OFF

    class RateSelect(MideaIntEnum):
        OFF = 100

        # 2 levels
        GEAR_50 = 50
        GEAR_75 = 75

        # 5 levels
        LEVEL_1 = 1
        LEVEL_2 = 20
        LEVEL_3 = 40
        LEVEL_4 = 60
        LEVEL_5 = 80

        DEFAULT = OFF

    class BreezeAwayDirection(MideaIntEnum):
        OFF = 0
        UP = 2
        DOWN = 3

        DEFAULT = OFF

    class BreezeMode(MideaIntEnum):
        OFF = 1
        BREEZE_AWAY = 2
        BREEZE_MILD = 3
        BREEZELESS = 4

        DEFAULT = OFF

    class FreshAirFanSpeed(MideaIntEnum):
        OFF = 0
        LOW = 40
        MEDIUM = 60
        HIGH = 80
        BOOST = 100

        DEFAULT = OFF

    class AuxHeatMode(MideaIntEnum):
        OFF = 0
        AUX_HEAT = 1
        AUX_ONLY = 2

        DEFAULT = OFF

    class EnergyDataFormat(MideaIntEnum):
        BCD = 0
        BINARY = 1

    class Capability(Flag):
        # Fan
        CUSTOM_FAN_SPEED = auto()

        # Presets
        ECO = auto()
        FREEZE_PROTECTION = auto()
        IECO_COOL = auto()
        IECO_HEAT = auto()
        TURBO_COOL = auto()
        TURBO_HEAT = auto()

        # UI
        DISPLAY_CONTROL = auto()
        ENERGY_STATS = auto()
        FILTER_REMINDER = auto()

        HUMIDITY = auto()
        TARGET_HUMIDITY = auto()

        # Swing
        SWING_HORIZONTAL_ANGLE = auto()
        SWING_VERTICAL_ANGLE = auto()

        # Breeze control
        BREEZE_AWAY = auto()
        BREEZE_AWAY_DIRECTION = auto()
        BREEZE_CONTROL = auto()
        BREEZELESS = auto()

        # Misc
        CASCADE = auto()
        FLASH = auto()
        FRESH_AIR = auto()
        OUT_SILENT = auto()
        PURIFIER = auto()
        SELF_CLEAN = auto()
        SOUND = auto()

        DEFAULT = (
            CUSTOM_FAN_SPEED |
            ECO | TURBO_COOL | TURBO_HEAT | FREEZE_PROTECTION |
            DISPLAY_CONTROL | FILTER_REMINDER |
            PURIFIER
        )

        # Aliases "deprecated" enums to keep overrides working
        IECO = IECO_COOL | IECO_HEAT
        TURBO = TURBO_COOL | TURBO_HEAT

    # Create a dict to map attributes to property values
    _PROPERTY_MAP = {
        PropertyId.BREEZE_AWAY: lambda s: s._breeze_mode == AirConditioner.BreezeMode.BREEZE_AWAY,
        PropertyId.BREEZE_AWAY_DIRECTION: lambda s: s._breeze_away_direction,
        PropertyId.BREEZE_CONTROL: lambda s: s._breeze_mode,
        PropertyId.BREEZELESS: lambda s: s._breeze_mode == AirConditioner.BreezeMode.BREEZELESS,
        PropertyId.CASCADE: lambda s: s._cascade_mode,
        PropertyId.FLASH: lambda s: s._flash,
        PropertyId.FRESH_AIR: lambda s: s._fresh_air_fan_speed,
        PropertyId.IECO: lambda s: (s._ieco_number, s._ieco),
        PropertyId.OUT_SILENT: lambda s: s._out_silent,
        PropertyId.RATE_SELECT: lambda s: s._rate_select,
        PropertyId.SOUND: lambda s: s._sound,
        PropertyId.SWING_LR_ANGLE: lambda s: s._horizontal_swing_angle,
        PropertyId.SWING_UD_ANGLE: lambda s: s._vertical_swing_angle,
    }

    _SUPPORTED_CAPABILITY_OVERRIDES = {
        "min_target_temperature": ("_min_target_temperature", float),
        "max_target_temperature": ("_max_target_temperature", float),
        "supported_modes": ("_supported_op_modes", OperationalMode),
        "supported_swing_modes": ("_supported_swing_modes", SwingMode),
        "supported_fan_speeds": ("_supported_fan_speeds", FanSpeed),
        "supported_aux_modes": ("_supported_aux_modes", AuxHeatMode),
        "supported_rate_selects": ("_supported_rate_selects", RateSelect),
        "additional_capabilities": ("_capabilities", Capability),
    }

    def __init__(self, ip: str, device_id: int,  port: int, **kwargs) -> None:
        super().__init__(ip=ip, port=port, device_id=device_id,
                         device_type=DeviceType.AIR_CONDITIONER, **kwargs)

        # Basic controls
        self._power_state = False
        self._target_temperature = 17.0
        self._target_humidity = 40

        self._operational_mode = AirConditioner.OperationalMode.AUTO
        self._fan_speed = AirConditioner.FanSpeed.AUTO
        self._swing_mode = AirConditioner.SwingMode.OFF

        self._eco = False
        self._turbo = False
        self._freeze_protection = False
        self._sleep = False

        self._fahrenheit_unit = False  # Display temperature in Fahrenheit
        self._display_on = False
        self._sound = False

        # Advanced controls
        self._follow_me = False
        self._purifier = False
        self._ieco = False
        self._ieco_number = 1
        self._flash = False
        self._out_silent = False

        self._horizontal_swing_angle = AirConditioner.SwingAngle.OFF
        self._vertical_swing_angle = AirConditioner.SwingAngle.OFF
        self._cascade_mode = AirConditioner.CascadeMode.OFF
        self._fresh_air_fan_speed = AirConditioner.FreshAirFanSpeed.OFF
        self._rate_select = AirConditioner.RateSelect.OFF
        self._breeze_mode = AirConditioner.BreezeMode.OFF
        self._breeze_away_direction = AirConditioner.BreezeAwayDirection.OFF
        self._aux_mode = AirConditioner.AuxHeatMode.OFF

        # Relative countdown timers in minutes. 0 indicates the timer is disabled.
        self._on_timer = 0
        self._off_timer = 0
        # Set when a timer value is changed so the next apply() asserts the
        # "timingIsValid" bit. Unrelated changes leave it clear so they do not
        # restart a running countdown.
        self._timer_dirty = False

        # Sensors
        self._indoor_temperature = None
        self._indoor_humidity = None
        self._outdoor_temperature = None

        self._filter_alert = None
        self._error_code = None
        self._self_clean_active = None
        self._defrost_active = None
        self._outdoor_fan_speed = None

        self._total_energy_usage = {
            AirConditioner.EnergyDataFormat.BCD: None,
            AirConditioner.EnergyDataFormat.BINARY: None,
        }
        self._current_energy_usage = {
            AirConditioner.EnergyDataFormat.BCD: None,
            AirConditioner.EnergyDataFormat.BINARY: None,
        }
        self._real_time_power_usage = {
            AirConditioner.EnergyDataFormat.BCD: None,
            AirConditioner.EnergyDataFormat.BINARY: None,
        }
        self._use_binary_energy = False  # Deprecated

        # Group 1 — outdoor unit performance data
        self._target_compressor_frequency: Optional[int] = None
        self._compressor_frequency: Optional[int] = None
        self._compressor_current: Optional[int] = None
        self._compressor_voltage: Optional[int] = None
        # Refrigerant circuit temperatures
        self._indoor_coil_temperature: Optional[float] = None
        self._outdoor_coil_temperature: Optional[float] = None
        self._discharge_pipe_temperature: Optional[int] = None

        # Group 2 — indoor unit fan data
        self._target_indoor_fan_speed: Optional[int] = None
        self._indoor_fan_speed: Optional[int] = None
        self._water_pump_running: Optional[bool] = None

        # Group 7 — outdoor unit power
        self._outdoor_unit_power: Optional[float] = None

        # Group 11 — louvers angles
        self._horizontal_louvers_angle: Optional[int] = None
        self._vertical_louvers_angle: Optional[int] = None

        # Capabilities
        self._min_target_temperature = 16
        self._max_target_temperature = 30

        self._capabilities: CapabilityManager = CapabilityManager(
            AirConditioner.Capability.DEFAULT)

        self._supported_op_modes = cast(
            list[AirConditioner.OperationalMode], AirConditioner.OperationalMode.list())
        self._supported_swing_modes = cast(
            list[AirConditioner.SwingMode], AirConditioner.SwingMode.list())
        self._supported_fan_speeds = cast(
            list[AirConditioner.FanSpeed], AirConditioner.FanSpeed.list())
        self._supported_rate_selects = [AirConditioner.RateSelect.OFF]
        self._supported_aux_modes = [AirConditioner.AuxHeatMode.OFF]

        # Misc
        self._request_group1_data = False
        self._request_group2_data = False
        self._request_group4_data = False
        self._request_group5_data = False
        self._request_group7_data = False
        self._request_group11_data = False

        # Default to assuming device can't handle any properties
        self._supported_properties = set()
        self._updated_properties = set()

    def _update_state(self, res: Response) -> None:
        """Update the local state from a device state response."""

        if isinstance(res, StateResponse):
            _LOGGER.debug("State response payload from device %s: %s",
                          self.id, res)

            self._power_state = res.power_on

            self._target_temperature = res.target_temperature
            self._operational_mode = cast(
                AirConditioner.OperationalMode,
                AirConditioner.OperationalMode.get_from_value(res.operational_mode))

            if self.supports_custom_fan_speed:
                # Attempt to fetch enum of fan speed, but fallback to raw int if custom
                try:
                    self._fan_speed = AirConditioner.FanSpeed(
                        cast(int, res.fan_speed))
                except ValueError:
                    self._fan_speed = cast(int, res.fan_speed)
            else:
                self._fan_speed = AirConditioner.FanSpeed.get_from_value(
                    res.fan_speed)

            self._swing_mode = cast(
                AirConditioner.SwingMode,
                AirConditioner.SwingMode.get_from_value(res.swing_mode))

            self._eco = res.eco
            self._turbo = res.turbo
            self._freeze_protection = res.freeze_protection
            self._sleep = res.sleep

            self._indoor_temperature = res.indoor_temperature
            self._outdoor_temperature = res.outdoor_temperature

            self._display_on = res.display_on
            self._fahrenheit_unit = res.fahrenheit

            self._filter_alert = res.filter_alert

            self._follow_me = res.follow_me
            self._purifier = res.purifier

            self._target_humidity = res.target_humidity

            if res.independent_aux_heat:
                self._aux_mode = AirConditioner.AuxHeatMode.AUX_ONLY
            elif res.aux_heat:
                self._aux_mode = AirConditioner.AuxHeatMode.AUX_HEAT
            else:
                self._aux_mode = AirConditioner.AuxHeatMode.OFF

            self._error_code = res.error_code

            self._on_timer = res.on_timer
            self._off_timer = res.off_timer

        elif isinstance(res, PropertiesResponse):
            _LOGGER.debug(
                "Properties response payload from device %s: %s", self.id, res)

            if (angle := res.get_property(PropertyId.SWING_LR_ANGLE)) is not None:
                self._horizontal_swing_angle = cast(
                    AirConditioner.SwingAngle,
                    AirConditioner.SwingAngle.get_from_value(angle))

            if (angle := res.get_property(PropertyId.SWING_UD_ANGLE)) is not None:
                self._vertical_swing_angle = cast(
                    AirConditioner.SwingAngle,
                    AirConditioner.SwingAngle.get_from_value(angle))

            if (cascade := res.get_property(PropertyId.CASCADE)) is not None:
                self._cascade_mode = cast(
                    AirConditioner.CascadeMode,
                    AirConditioner.CascadeMode.get_from_value(cascade))

            if (value := res.get_property(PropertyId.FLASH)) is not None:
                self._flash = value

            if (fresh_air := res.get_property(PropertyId.FRESH_AIR)) is not None:
                self._fresh_air_fan_speed = cast(
                    AirConditioner.FreshAirFanSpeed,
                    AirConditioner.FreshAirFanSpeed.get_from_value(fresh_air))

            if (value := res.get_property(PropertyId.SELF_CLEAN)) is not None:
                self._self_clean_active = value

            if (rate := res.get_property(PropertyId.RATE_SELECT)) is not None:
                self._rate_select = cast(
                    AirConditioner.RateSelect,
                    AirConditioner.RateSelect.get_from_value(rate))

            # Breeze control supersedes breeze away and breezeless
            if (value := res.get_property(PropertyId.BREEZE_CONTROL)) is not None:
                self._breeze_mode = (AirConditioner.BreezeMode(value) if value in AirConditioner.BreezeMode.list()
                                     else AirConditioner.BreezeMode.OFF)
            else:
                if (value := res.get_property(PropertyId.BREEZE_AWAY)) is not None:
                    self._breeze_mode = (AirConditioner.BreezeMode.BREEZE_AWAY if value
                                         else AirConditioner.BreezeMode.OFF)

                if (value := res.get_property(PropertyId.BREEZELESS)) is not None:
                    self._breeze_mode = (AirConditioner.BreezeMode.BREEZELESS if value
                                         else AirConditioner.BreezeMode.OFF)

            if (value := res.get_property(PropertyId.BREEZE_AWAY_DIRECTION)) is not None:
                self._breeze_away_direction = cast(
                    AirConditioner.BreezeAwayDirection,
                    AirConditioner.BreezeAwayDirection.get_from_value(value))

            if (value := res.get_property(PropertyId.IECO)) is not None:
                self._ieco = value

            if (value := res.get_property(PropertyId.OUT_SILENT)) is not None:
                self._out_silent = value

            if (value := res.get_property(PropertyId.SOUND)) is not None:
                self._sound = value

        elif isinstance(res, Group1Response):
            _LOGGER.debug("Group 1 response payload from device %s: %s",
                          self.id, res)

            self._target_compressor_frequency = res.target_compressor_frequency
            self._target_compressor_frequency = res.target_compressor_frequency
            self._compressor_frequency = res.compressor_frequency
            self._compressor_current = res.compressor_current
            self._compressor_voltage = res.compressor_voltage
            # self._indoor_temperature = res.indoor_temperature
            self._indoor_coil_temperature = res.indoor_coil_temperature
            self._outdoor_coil_temperature = res.outdoor_coil_temperature
            # self._outdoor_temperature = res.outdoor_temperature
            self._discharge_pipe_temperature = res.discharge_pipe_temperature

        elif isinstance(res, Group2Response):
            _LOGGER.debug("Group 2 response payload from device %s: %s",
                          self.id, res)

            self._target_indoor_fan_speed = res.target_indoor_fan_speed
            self._indoor_fan_speed = res.indoor_fan_speed
            self._water_pump_running = res.water_pump_running

        elif isinstance(res, Group4Response):
            _LOGGER.debug("Group 4 (energy data) response payload from device %s: %s",
                          self.id, res)

            self._total_energy_usage = {AirConditioner.EnergyDataFormat.BCD: res.total_energy,
                                        AirConditioner.EnergyDataFormat.BINARY: res.total_energy_binary}

            self._current_energy_usage = {AirConditioner.EnergyDataFormat.BCD: res.current_energy,
                                          AirConditioner.EnergyDataFormat.BINARY: res.current_energy_binary}

            self._real_time_power_usage = {AirConditioner.EnergyDataFormat.BCD: res.real_time_power,
                                           AirConditioner.EnergyDataFormat.BINARY: res.real_time_power_binary}

        elif isinstance(res, Group5Response):
            _LOGGER.debug(
                "Group 5 response payload from device %s: %s", self.id, res)

            self._indoor_humidity = res.humidity
            self._outdoor_fan_speed = res.outdoor_fan_speed
            self._defrost_active = res.defrost

        elif isinstance(res, Group7Response):
            _LOGGER.debug("Group 7 response payload from device %s: %s",
                          self.id, res)

            self._outdoor_unit_power = res.outdoor_unit_power

        elif isinstance(res, Group11Response):
            _LOGGER.debug("Group 11 response payload from device %s: %s",
                          self.id, res)

            self._horizontal_louvers_angle = res.horizontal_louvers_angle
            self._vertical_louvers_angle = res.vertical_louvers_angle

        else:
            _LOGGER.debug("Ignored unknown response from device %s: %s",
                          self.id, res)

    def _update_capabilities(self, res: CapabilitiesResponse) -> None:
        # Build list of supported operation modes
        op_modes = [AirConditioner.OperationalMode.FAN_ONLY]
        if res.dry_mode:
            op_modes.append(AirConditioner.OperationalMode.DRY)
        if res.cool_mode:
            op_modes.append(AirConditioner.OperationalMode.COOL)
        if res.heat_mode:
            op_modes.append(AirConditioner.OperationalMode.HEAT)
        if res.auto_mode:
            op_modes.append(AirConditioner.OperationalMode.AUTO)
        if res.target_humidity:
            # Add SMART_DRY support if target humidity is supported
            op_modes.append(AirConditioner.OperationalMode.SMART_DRY)

        self._supported_op_modes = op_modes

        # Build list of supported swing modes
        swing_modes = [AirConditioner.SwingMode.OFF]
        if res.swing_horizontal:
            swing_modes.append(AirConditioner.SwingMode.HORIZONTAL)
        if res.swing_vertical:
            swing_modes.append(AirConditioner.SwingMode.VERTICAL)
        if res.swing_both:
            swing_modes.append(AirConditioner.SwingMode.BOTH)

        self._supported_swing_modes = swing_modes

       # Build list of supported fan speeds
        fan_speeds = []
        if res.fan_silent:
            fan_speeds.append(AirConditioner.FanSpeed.SILENT)
        if res.fan_low:
            fan_speeds.append(AirConditioner.FanSpeed.LOW)
        if res.fan_medium:
            fan_speeds.append(AirConditioner.FanSpeed.MEDIUM)
        if res.fan_high:
            fan_speeds.append(AirConditioner.FanSpeed.HIGH)
        if res.fan_auto:
            fan_speeds.append(AirConditioner.FanSpeed.AUTO)
        if res.fan_custom:
            # Include additional MAX and MIN speed if custom speeds are supported
            fan_speeds.append(AirConditioner.FanSpeed.MAX)
            fan_speeds.append(AirConditioner.FanSpeed.MIN)

        self._supported_fan_speeds = fan_speeds
        self._capabilities.set(
            AirConditioner.Capability.CUSTOM_FAN_SPEED, res.fan_custom)

        self._capabilities.set(AirConditioner.Capability.ECO, res.eco)
        self._capabilities.set(
            AirConditioner.Capability.TURBO_COOL, res.turbo_cool)
        self._capabilities.set(
            AirConditioner.Capability.TURBO_HEAT, res.turbo_heat)
        self._capabilities.set(
            AirConditioner.Capability.FREEZE_PROTECTION, res.freeze_protection)

        self._capabilities.set(
            AirConditioner.Capability.DISPLAY_CONTROL, res.display_control)
        self._capabilities.set(
            AirConditioner.Capability.FILTER_REMINDER, res.filter_reminder)

        self._capabilities.set(AirConditioner.Capability.PURIFIER, res.anion)

        # Build list of supported aux heating modes
        aux_modes = [AirConditioner.AuxHeatMode.OFF]
        if res.aux_electric_heat or res.aux_heat_mode:
            aux_modes.append(AirConditioner.AuxHeatMode.AUX_HEAT)
        if res.aux_mode:
            aux_modes.append(AirConditioner.AuxHeatMode.AUX_ONLY)

        self._supported_aux_modes = aux_modes

        self._min_target_temperature = res.min_temperature
        self._max_target_temperature = res.max_temperature

        # Allow capabilities to enable energy usage requests, but not disable them
        # We've seen devices that claim no capability but return energy data
        self._request_group4_data |= res.energy_stats

        self._capabilities.set(
            AirConditioner.Capability.HUMIDITY, res.humidity)
        self._capabilities.set(
            AirConditioner.Capability.TARGET_HUMIDITY, res.target_humidity)

        self._capabilities.set(
            AirConditioner.Capability.SWING_VERTICAL_ANGLE, res.swing_vertical_angle)
        self._capabilities.set(
            AirConditioner.Capability.SWING_HORIZONTAL_ANGLE, res.swing_horizontal_angle)

        self._capabilities.set(AirConditioner.Capability.CASCADE, res.cascade)

        self._capabilities.set(AirConditioner.Capability.FLASH, res.flash)

        self._capabilities.set(
            AirConditioner.Capability.FRESH_AIR, res.fresh_air)

        self._capabilities.set(
            AirConditioner.Capability.SELF_CLEAN, res.self_clean)

        # Add supported rate select levels
        if (rates := res.rate_select_levels) is not None:
            if rates > 2:
                self._supported_rate_selects = [
                    AirConditioner.RateSelect.OFF,
                    AirConditioner.RateSelect.LEVEL_5,
                    AirConditioner.RateSelect.LEVEL_4,
                    AirConditioner.RateSelect.LEVEL_3,
                    AirConditioner.RateSelect.LEVEL_2,
                    AirConditioner.RateSelect.LEVEL_1,
                ]
            else:
                self._supported_rate_selects = [
                    AirConditioner.RateSelect.OFF,
                    AirConditioner.RateSelect.GEAR_75,
                    AirConditioner.RateSelect.GEAR_50,
                ]

        # Breeze control supersedes breeze away and breezeless
        self._capabilities.set(
            AirConditioner.Capability.BREEZE_CONTROL, res.breeze_control)
        if not res.breeze_control:
            self._capabilities.set(
                AirConditioner.Capability.BREEZE_AWAY, res.breeze_away)
            self._capabilities.set(
                AirConditioner.Capability.BREEZELESS, res.breezeless)

        self._capabilities.set(
            AirConditioner.Capability.BREEZE_AWAY_DIRECTION, res.breeze_away_direction)

        self._capabilities.set(
            AirConditioner.Capability.IECO_COOL, res.ieco_cool)
        self._capabilities.set(
            AirConditioner.Capability.IECO_HEAT, res.ieco_heat)
        self._ieco_number = res.ieco_number

        self._capabilities.set(
            AirConditioner.Capability.OUT_SILENT, res.out_silent)

        self._capabilities.set(
            AirConditioner.Capability.SOUND, res.sound)

        # Update supported properties from capabilities
        self._update_supported_properties()

    def _update_supported_properties(self) -> None:
        """Update supported properties based on device capabilities."""
        # Map of capability flag to property ID
        _CAPABILITY_MAP = {
            AirConditioner.Capability.BREEZE_AWAY: PropertyId.BREEZE_AWAY,
            AirConditioner.Capability.BREEZE_AWAY_DIRECTION: PropertyId.BREEZE_AWAY_DIRECTION,
            AirConditioner.Capability.BREEZE_CONTROL: PropertyId.BREEZE_CONTROL,
            AirConditioner.Capability.BREEZELESS: PropertyId.BREEZELESS,
            AirConditioner.Capability.CASCADE: PropertyId.CASCADE,
            AirConditioner.Capability.FLASH: PropertyId.FLASH,
            AirConditioner.Capability.FRESH_AIR: PropertyId.FRESH_AIR,
            AirConditioner.Capability.IECO_COOL: PropertyId.IECO,
            AirConditioner.Capability.IECO_HEAT: PropertyId.IECO,
            AirConditioner.Capability.OUT_SILENT: PropertyId.OUT_SILENT,
            AirConditioner.Capability.SELF_CLEAN: PropertyId.SELF_CLEAN,
            AirConditioner.Capability.SOUND: PropertyId.SOUND,
            AirConditioner.Capability.SWING_HORIZONTAL_ANGLE: PropertyId.SWING_LR_ANGLE,
            AirConditioner.Capability.SWING_VERTICAL_ANGLE: PropertyId.SWING_UD_ANGLE,
        }

        # Clear existing properties
        self._supported_properties.clear()

        # Test each capability
        for cap, prop in _CAPABILITY_MAP.items():
            if self._capabilities.has(cap):
                self._supported_properties.add(prop)

        # Rate select is a special case. It's property based but not controlled by a capability flag
        if self._supported_rate_selects != [AirConditioner.RateSelect.OFF]:
            self._supported_properties.add(PropertyId.RATE_SELECT)

    async def _send_commands_get_responses(self, commands: Union[Command, list[Command]]) -> list[Response]:
        """Send a list of commands and return all valid responses."""

        responses: list[bytes] = []
        for cmd in commands if isinstance(commands, list) else [commands]:
            responses.extend(await super()._send_command(cmd))

        # Device is online if any response received
        self._online = len(responses) > 0

        valid_responses = []
        for data in responses:
            try:
                # Construct response from data
                response = Response.construct(data)
            except (InvalidFrameException, InvalidResponseException) as e:
                _LOGGER.error(e)
                continue

            valid_responses.append(response)

        # Device is supported if online and any supported response is received
        self._supported |= self._online and len(valid_responses) > 0

        return valid_responses

    async def _send_command_get_response_with_class(self, command, response_class: type[Response]) -> Optional[Response]:
        """Send a command and return the first response of the requested class."""
        for response in await self._send_commands_get_responses(command):
            if isinstance(response, response_class):
                return response

            _LOGGER.debug("Ignored response of type %s from device %s: %s",
                          type(response), self.id, response)

        return None

    async def get_capabilities(self) -> None:
        """Fetch the device capabilities."""

        # Send capabilities request and get a response
        cmd = GetCapabilitiesCommand()
        response = await self._send_command_get_response_with_class(cmd, CapabilitiesResponse)
        if response is None:
            _LOGGER.error(
                "Failed to query capabilities from device %s.", self.id)
            return

        response = cast(CapabilitiesResponse, response)

        _LOGGER.debug("Capabilities response payload from device %s: %s",
                      self.id, response)
        _LOGGER.debug("Raw capabilities: %s", response.raw_capabilities)

        # Send 2nd capabilities request if needed
        if response.additional_capabilities:
            cmd = GetCapabilitiesCommand(True)
            additional_response = await self._send_command_get_response_with_class(cmd, CapabilitiesResponse)
            if additional_response:
                additional_response = cast(
                    CapabilitiesResponse, additional_response)

                _LOGGER.debug(
                    "Additional capabilities response payload from device %s: %s", self.id, additional_response)

                # Merge additional capabilities
                response.merge(additional_response)

                _LOGGER.debug("Merged raw capabilities: %s",
                              response.raw_capabilities)
            else:
                _LOGGER.warning(
                    "Failed to query additional capabilities from device %s.", self.id)

        # Update device capabilities
        self._update_capabilities(response)

    async def toggle_display(self) -> None:
        """Toggle the device display if the device supports it."""

        if not self.supports_display_control:
            _LOGGER.warning(
                "Device %s is not capable of display control.", self.id)

        # Send the command and ignore all responses
        cmd = ToggleDisplayCommand()
        cmd.beep_on = self._sound
        await self._send_commands_get_responses(cmd)

        # Force a refresh to get the updated display state
        await self.refresh()

    async def send_follow_me_temperature(self, temperature: float) -> None:
        """Report an external "Follow Me" temperature to the device."""

        # Send command and ignore response
        cmd = SetFollowMeTemperatureCommand()
        cmd.beep_on = self._sound
        cmd.temperature = temperature

        response = await self._send_command_get_response_with_class(cmd, StateResponse)
        if response:
            self._update_state(response)
            if not self._follow_me:
                _LOGGER.warning(
                    "Device %s follow me is not enabled.", self.id)
        else:
            _LOGGER.error(
                "Device %s did not respond to follow me temperature command.", self.id)

    async def start_self_clean(self) -> None:
        """Start a self cleaning if the device supports it."""

        # Start self clean via properties command
        await self._apply_properties({
            PropertyId.SELF_CLEAN: True,
        })

    async def refresh(self) -> None:
        """Refresh the local copy of the device state by sending a GetState command."""

        commands = []

        # Always request state updates
        commands.append(GetStateCommand())

        # Request Group 1 data (outdoor unit performance) if enabled
        if self._request_group1_data:
            commands.append(GetGroupDataCommand(1))

        # Request Group 2 data (indoor fan speed) if enabled
        if self._request_group2_data:
            commands.append(GetGroupDataCommand(2))

        # Request Group 4 data (energy stats) if supported
        if self._request_group4_data:
            commands.append(GetGroupDataCommand(4))

        # Request Group 5 data if humidity is supported or otherwise enabled
        if self.supports_humidity or self._request_group5_data:
            commands.append(GetGroupDataCommand(5))

        # Request Group 7 data (outdoor unit power) if enabled
        if self._request_group7_data:
            commands.append(GetGroupDataCommand(7))

        # Request Group 11 data (louvers angles) if enabled
        if self._request_group11_data:
            commands.append(GetGroupDataCommand(11))

            # Update supported properties
        if len(self._supported_properties):
            commands.append(GetPropertiesCommand(self._supported_properties))

        # Send all commands and collect responses
        responses = await self._send_commands_get_responses(commands)

        # Update state from responses
        for response in responses:
            self._update_state(response)

    async def _apply_properties(self, properties: dict[PropertyId, Union[int, bool]]) -> None:
        """Apply the provided properties to the device."""

        # Warn if attempting to update a property that isn't supported
        for prop in (properties.keys() - self._supported_properties):
            _LOGGER.warning(
                "Device %s is not capable of property %r.", self.id, prop)

        # Always add buzzer property
        properties[PropertyId.BUZZER] = self._sound

        # Build command with properties
        cmd = SetPropertiesCommand(properties)
        for response in await self._send_commands_get_responses(cmd):
            self._update_state(response)

    async def apply(self) -> None:
        """Apply the local state to the device."""

        # Warn if trying to apply unsupported modes
        if self._operational_mode not in self.supported_operation_modes:
            _LOGGER.warning(
                "Device %s is not capable of operational mode %r.",  self.id, self._operational_mode)

        if (self._fan_speed not in self.supported_fan_speeds
                and not self.supports_custom_fan_speed):
            _LOGGER.warning(
                "Device %s is not capable of fan speed %r.",  self.id, self._fan_speed)

        if self._swing_mode not in self.supported_swing_modes:
            _LOGGER.warning(
                "Device %s is not capable of swing mode %r.",  self.id, self._swing_mode)

        if self._turbo and not self.supports_turbo:
            _LOGGER.warning("Device %s is not capable of turbo mode.", self.id)

        if self._eco and not self.supports_eco:
            _LOGGER.warning("Device %s is not capable of eco mode.",  self.id)

        if self._freeze_protection and not self.supports_freeze_protection:
            _LOGGER.warning(
                "Device %s is not capable of freeze protection.", self.id)

        if self._rate_select != AirConditioner.RateSelect.OFF and self._rate_select not in self.supported_rate_selects:
            _LOGGER.warning(
                "Device %s is not capable of rate select %r.",  self.id, self._rate_select)

        if self._aux_mode != AirConditioner.AuxHeatMode.OFF and self._aux_mode not in self.supported_aux_modes:
            _LOGGER.warning(
                "Device is not capable of aux mode %r.", self._aux_mode)

        # Define function to return value or a default if value is None
        def or_default(v, d) -> Any: return v if v is not None else d

        cmd = SetStateCommand()
        cmd.beep_on = self._sound
        cmd.power_on = or_default(self._power_state, False)
        cmd.target_temperature = or_default(self._target_temperature, 25)
        cmd.operational_mode = self._operational_mode
        cmd.fan_speed = self._fan_speed
        cmd.swing_mode = self._swing_mode
        cmd.eco = or_default(self._eco, False)
        cmd.turbo = or_default(self._turbo, False)
        cmd.freeze_protection = or_default(
            self._freeze_protection, False)
        cmd.sleep = or_default(self._sleep, False)
        cmd.fahrenheit = or_default(self._fahrenheit_unit, False)
        cmd.follow_me = or_default(self._follow_me, False)
        cmd.purifier = or_default(self._purifier, False)
        cmd.target_humidity = or_default(self._target_humidity, 40)
        cmd.aux_heat = self._aux_mode == AirConditioner.AuxHeatMode.AUX_HEAT
        cmd.independent_aux_heat = self._aux_mode == AirConditioner.AuxHeatMode.AUX_ONLY
        cmd.on_timer = self._on_timer
        cmd.off_timer = self._off_timer
        # Only assert timingIsValid when a timer was actually changed, so an
        # unrelated control change does not reset a running countdown.
        cmd.timer_valid = self._timer_dirty

        # Clear before sending so a timer set while awaiting is not lost
        self._timer_dirty = False

        # Process any state responses from the device
        for response in await self._send_commands_get_responses(cmd):
            self._update_state(response)

        # Done if no properties need updating
        if not len(self._updated_properties):
            return

        # Get current state of updated properties
        props = {
            k: self._PROPERTY_MAP[k](self)
            for k in self._updated_properties & self._PROPERTY_MAP.keys()
        }

        # Apply new properties
        await self._apply_properties(props)

        # Reset updated properties set
        self._updated_properties.clear()

    def override_capabilities(self, overrides: dict[str, Any], **kwargs) -> None:
        """Override device capabilities via serialized dict."""
        # Apply overrides
        super().override_capabilities(overrides, **kwargs)

        # Update supported properties
        self._update_supported_properties()

    @property
    def power_state(self) -> Optional[bool]:
        return self._power_state

    @power_state.setter
    def power_state(self, state: bool) -> None:
        self._power_state = state

    @property
    def fahrenheit(self) -> Optional[bool]:
        return self._fahrenheit_unit

    @fahrenheit.setter
    def fahrenheit(self, enabled: bool) -> None:
        self._fahrenheit_unit = enabled

    @property
    def min_target_temperature(self) -> float:
        return self._min_target_temperature

    @property
    def max_target_temperature(self) -> float:
        return self._max_target_temperature

    @property
    def target_temperature(self) -> Optional[float]:
        return self._target_temperature

    @target_temperature.setter
    def target_temperature(self, temperature_celsius: float) -> None:
        self._target_temperature = temperature_celsius

    @property
    def indoor_temperature(self) -> Optional[float]:
        return self._indoor_temperature

    @property
    def outdoor_temperature(self) -> Optional[float]:
        return self._outdoor_temperature

    @property
    def supported_operation_modes(self) -> list[OperationalMode]:
        return self._supported_op_modes

    @property
    def operational_mode(self) -> OperationalMode:
        return self._operational_mode

    @operational_mode.setter
    def operational_mode(self, mode: OperationalMode) -> None:
        self._operational_mode = mode

    @property
    def supported_fan_speeds(self) -> list[FanSpeed]:
        return self._supported_fan_speeds

    @property
    def supports_custom_fan_speed(self) -> bool:
        return self._capabilities.has(AirConditioner.Capability.CUSTOM_FAN_SPEED)

    @property
    def fan_speed(self) -> FanSpeed | int:
        return self._fan_speed

    @fan_speed.setter
    def fan_speed(self, speed: FanSpeed | int | float) -> None:
        # Convert float as needed
        if isinstance(speed, float):
            speed = int(speed)

        self._fan_speed = speed

    @property
    def on_timer(self) -> int:
        """Relative power-on countdown timer in minutes. 0 indicates disabled."""
        return self._on_timer

    @on_timer.setter
    def on_timer(self, minutes: int) -> None:
        # Clamp to the representable range (max 24 hours, 0 disables)
        self._on_timer = max(0, min(int(minutes), 24 * 60))
        self._timer_dirty = True

    @property
    def off_timer(self) -> int:
        """Relative power-off countdown timer in minutes. 0 indicates disabled."""
        return self._off_timer

    @off_timer.setter
    def off_timer(self, minutes: int) -> None:
        # Clamp to the representable range (max 24 hours, 0 disables)
        self._off_timer = max(0, min(int(minutes), 24 * 60))
        self._timer_dirty = True

    @property
    def supports_breeze_away(self) -> bool:
        return self._capabilities.has(AirConditioner.Capability.BREEZE_AWAY | AirConditioner.Capability.BREEZE_CONTROL)

    @property
    def breeze_away(self) -> Optional[bool]:
        return self._breeze_mode == AirConditioner.BreezeMode.BREEZE_AWAY

    @breeze_away.setter
    def breeze_away(self, enable: bool) -> None:
        self._breeze_mode = (AirConditioner.BreezeMode.BREEZE_AWAY if enable
                             else AirConditioner.BreezeMode.OFF)

        self._updated_properties.add(
            PropertyId.BREEZE_CONTROL if self._capabilities.has(AirConditioner.Capability.BREEZE_CONTROL)
            else PropertyId.BREEZE_AWAY)

    @property
    def supports_breeze_away_direction(self) -> bool:
        return self._capabilities.has(AirConditioner.Capability.BREEZE_AWAY_DIRECTION)

    @property
    def breeze_away_direction(self) -> BreezeAwayDirection:
        return self._breeze_away_direction

    @breeze_away_direction.setter
    def breeze_away_direction(self, direction: BreezeAwayDirection) -> None:
        self._breeze_away_direction = direction

        self._updated_properties.add(PropertyId.BREEZE_AWAY_DIRECTION)

        # Breeze away direction is apparently only  accepted when accompanying a breeze away/mode command
        self._updated_properties.add(
            PropertyId.BREEZE_CONTROL if self._capabilities.has(AirConditioner.Capability.BREEZE_CONTROL)
            else PropertyId.BREEZE_AWAY)

    @property
    def supports_breeze_mild(self) -> bool:
        return self._capabilities.has(AirConditioner.Capability.BREEZE_CONTROL)

    @property
    def breeze_mild(self) -> Optional[bool]:
        return self._breeze_mode == AirConditioner.BreezeMode.BREEZE_MILD

    @breeze_mild.setter
    def breeze_mild(self, enable: bool) -> None:
        self._breeze_mode = (AirConditioner.BreezeMode.BREEZE_MILD if enable
                             else AirConditioner.BreezeMode.OFF)

        self._updated_properties.add(PropertyId.BREEZE_CONTROL)

    @property
    def supports_breezeless(self) -> bool:
        return self._capabilities.has(AirConditioner.Capability.BREEZELESS | AirConditioner.Capability.BREEZE_CONTROL)

    @property
    def breezeless(self) -> Optional[bool]:
        return self._breeze_mode == AirConditioner.BreezeMode.BREEZELESS

    @breezeless.setter
    def breezeless(self, enable: bool) -> None:
        self._breeze_mode = (AirConditioner.BreezeMode.BREEZELESS if enable
                             else AirConditioner.BreezeMode.OFF)

        self._updated_properties.add(
            PropertyId.BREEZE_CONTROL if self._capabilities.has(AirConditioner.Capability.BREEZE_CONTROL)
            else PropertyId.BREEZELESS)

    @property
    def supported_swing_modes(self) -> list[SwingMode]:
        return self._supported_swing_modes

    @property
    def swing_mode(self) -> SwingMode:
        return self._swing_mode

    @swing_mode.setter
    def swing_mode(self, mode: SwingMode) -> None:
        self._swing_mode = mode

    @property
    def supports_horizontal_swing_angle(self) -> bool:
        return self._capabilities.has(AirConditioner.Capability.SWING_HORIZONTAL_ANGLE)

    @property
    def horizontal_swing_angle(self) -> SwingAngle:
        return self._horizontal_swing_angle

    @horizontal_swing_angle.setter
    def horizontal_swing_angle(self, angle: SwingAngle) -> None:
        self._horizontal_swing_angle = angle
        self._updated_properties.add(PropertyId.SWING_LR_ANGLE)

    @property
    def supports_vertical_swing_angle(self) -> bool:
        return self._capabilities.has(AirConditioner.Capability.SWING_VERTICAL_ANGLE)

    @property
    def vertical_swing_angle(self) -> SwingAngle:
        return self._vertical_swing_angle

    @vertical_swing_angle.setter
    def vertical_swing_angle(self, angle: SwingAngle) -> None:
        self._vertical_swing_angle = angle
        self._updated_properties.add(PropertyId.SWING_UD_ANGLE)

    @property
    def supports_cascade(self) -> bool:
        return self._capabilities.has(AirConditioner.Capability.CASCADE)

    @property
    def cascade_mode(self) -> CascadeMode:
        return self._cascade_mode

    @cascade_mode.setter
    def cascade_mode(self, mode: CascadeMode) -> None:
        self._cascade_mode = mode
        self._updated_properties.add(PropertyId.CASCADE)

    @property
    def supports_fresh_air(self) -> bool:
        return self._capabilities.has(AirConditioner.Capability.FRESH_AIR)

    @property
    def fresh_air_fan_speed(self) -> FreshAirFanSpeed:
        return self._fresh_air_fan_speed

    @fresh_air_fan_speed.setter
    def fresh_air_fan_speed(self, speed: FreshAirFanSpeed) -> None:
        self._fresh_air_fan_speed = speed
        self._updated_properties.add(PropertyId.FRESH_AIR)

    @property
    def supports_eco(self) -> bool:
        return self._capabilities.has(AirConditioner.Capability.ECO)

    @property
    def eco(self) -> Optional[bool]:
        return self._eco

    @eco.setter
    def eco(self, enabled: bool) -> None:
        self._eco = enabled

    @property
    def supports_ieco_cool(self) -> bool:
        return self._capabilities.has(AirConditioner.Capability.IECO_COOL)

    @property
    def supports_ieco_heat(self) -> bool:
        return self._capabilities.has(AirConditioner.Capability.IECO_HEAT)

    @property
    def supports_ieco(self) -> bool:
        return (self._capabilities.has(AirConditioner.Capability.IECO_COOL)
                or self._capabilities.has(AirConditioner.Capability.IECO_HEAT))

    @property
    def ieco(self) -> Optional[bool]:
        return self._ieco

    @ieco.setter
    def ieco(self, enabled: bool) -> None:
        self._ieco = enabled
        self._updated_properties.add(PropertyId.IECO)

    @property
    def supports_flash(self) -> bool:
        return self._capabilities.has(AirConditioner.Capability.FLASH)

    @property
    def flash(self) -> Optional[bool]:
        return self._flash

    @flash.setter
    def flash(self, enabled: bool) -> None:
        self._flash = enabled
        self._updated_properties.add(PropertyId.FLASH)

    @property
    def supports_turbo_cool(self) -> bool:
        return self._capabilities.has(AirConditioner.Capability.TURBO_COOL)

    @property
    def supports_turbo_heat(self) -> bool:
        return self._capabilities.has(AirConditioner.Capability.TURBO_HEAT)

    @property
    def supports_turbo(self) -> bool:
        return (self._capabilities.has(AirConditioner.Capability.TURBO_COOL)
                or self._capabilities.has(AirConditioner.Capability.TURBO_HEAT))

    @property
    def turbo(self) -> Optional[bool]:
        return self._turbo

    @turbo.setter
    def turbo(self, enabled: bool) -> None:
        self._turbo = enabled

    @property
    def supports_freeze_protection(self) -> bool:
        return self._capabilities.has(AirConditioner.Capability.FREEZE_PROTECTION)

    @property
    def freeze_protection(self) -> Optional[bool]:
        return self._freeze_protection

    @freeze_protection.setter
    def freeze_protection(self, enabled: bool) -> None:
        self._freeze_protection = enabled

    @property
    def sleep(self) -> Optional[bool]:
        return self._sleep

    @sleep.setter
    def sleep(self, enabled: bool) -> None:
        self._sleep = enabled

    @property
    def follow_me(self) -> Optional[bool]:
        return self._follow_me

    @follow_me.setter
    def follow_me(self, enabled: bool) -> None:
        self._follow_me = enabled

    @property
    def supports_purifier(self) -> bool:
        return self._capabilities.has(AirConditioner.Capability.PURIFIER)

    @property
    def purifier(self) -> Optional[bool]:
        return self._purifier

    @purifier.setter
    def purifier(self, enabled: bool) -> None:
        self._purifier = enabled

    @property
    def supports_display_control(self) -> bool:
        return self._capabilities.has(AirConditioner.Capability.DISPLAY_CONTROL)

    @property
    def display_on(self) -> Optional[bool]:
        return self._display_on

    @property
    def supports_sound(self) -> bool:
        return self._capabilities.has(AirConditioner.Capability.SOUND)

    @property
    def sound(self) -> Optional[bool]:
        return self._sound

    @sound.setter
    def sound(self, enabled: bool) -> None:
        self._sound = enabled
        self._updated_properties.add(PropertyId.SOUND)

    @property
    def supports_filter_reminder(self) -> bool:
        return self._capabilities.has(AirConditioner.Capability.FILTER_REMINDER)

    @property
    def filter_alert(self) -> Optional[bool]:
        return self._filter_alert

    @property
    def enable_energy_usage_requests(self) -> bool:
        return self._request_group4_data

    @enable_energy_usage_requests.setter
    def enable_energy_usage_requests(self, enable: bool) -> None:
        self._request_group4_data = enable

    def get_total_energy_usage(self, format: EnergyDataFormat = EnergyDataFormat.BCD) -> Optional[float]:
        return self._total_energy_usage[format]

    def get_current_energy_usage(self, format: EnergyDataFormat = EnergyDataFormat.BCD) -> Optional[float]:
        return self._current_energy_usage[format]

    def get_real_time_power_usage(self, format: EnergyDataFormat = EnergyDataFormat.BCD) -> Optional[float]:
        return self._real_time_power_usage[format]

    @property
    def supports_humidity(self) -> bool:
        return self._capabilities.has(AirConditioner.Capability.HUMIDITY)

    @property
    def indoor_humidity(self) -> Optional[int]:
        return self._indoor_humidity

    @property
    def supports_target_humidity(self) -> bool:
        return self._capabilities.has(AirConditioner.Capability.TARGET_HUMIDITY)

    @property
    def target_humidity(self) -> Optional[int]:
        return self._target_humidity

    @target_humidity.setter
    def target_humidity(self, humidity: int) -> None:
        self._target_humidity = humidity

    @property
    def supports_self_clean(self) -> bool:
        return self._capabilities.has(AirConditioner.Capability.SELF_CLEAN)

    @property
    def self_clean_active(self) -> Optional[bool]:
        return self._self_clean_active

    @property
    def supported_rate_selects(self) -> list[RateSelect]:
        return self._supported_rate_selects

    @property
    def rate_select(self) -> RateSelect:
        return self._rate_select

    @rate_select.setter
    def rate_select(self, rate: RateSelect) -> None:
        self._rate_select = rate
        self._updated_properties.add(PropertyId.RATE_SELECT)

    @property
    def supported_aux_modes(self) -> list[AuxHeatMode]:
        return self._supported_aux_modes

    @property
    def aux_mode(self) -> AuxHeatMode:
        return self._aux_mode

    @aux_mode.setter
    def aux_mode(self, mode: AuxHeatMode) -> None:
        self._aux_mode = mode

    @property
    def error_code(self) -> Optional[int]:
        return self._error_code

    @property
    def enable_group1_data_requests(self) -> bool:
        """Enable Group data 1 (outdoor unit performance data) queries."""
        return self._request_group1_data

    @enable_group1_data_requests.setter
    def enable_group1_data_requests(self, enable: bool) -> None:
        self._request_group1_data = enable

    @property
    def enable_group2_data_requests(self) -> bool:
        """Enable Group data 2 (indoor fan speed data) queries."""
        return self._request_group2_data

    @enable_group2_data_requests.setter
    def enable_group2_data_requests(self, enable: bool) -> None:
        self._request_group2_data = enable

    @property
    def enable_group5_data_requests(self) -> bool:
        """Enable Group data 5 (humidity, defrost, outdoor fan speed) queries."""
        return self._request_group5_data

    @enable_group5_data_requests.setter
    def enable_group5_data_requests(self, enable: bool) -> None:
        self._request_group5_data = enable

    @property
    def enable_group7_data_requests(self) -> bool:
        """Enable Group 7 data (outdoor unit power) queries."""
        return self._request_group7_data

    @enable_group7_data_requests.setter
    def enable_group7_data_requests(self, enable: bool) -> None:
        self._request_group7_data = enable

    @property
    def enable_group11_data_requests(self) -> bool:
        """Enable Group 11 data (louvers angles) queries."""
        return self._request_group11_data

    @enable_group11_data_requests.setter
    def enable_group11_data_requests(self, enable: bool) -> None:
        self._request_group11_data = enable

    @property
    def target_compressor_frequency(self) -> Optional[int]:
        """Target compressor operating frequency in Hz."""
        return self._target_compressor_frequency

    @property
    def compressor_frequency(self) -> Optional[int]:
        """Compressor operating frequency in Hz."""
        return self._compressor_frequency

    @property
    def compressor_current(self) -> Optional[int]:
        """Total current draw of the outdoor unit in Amperes."""
        return self._compressor_current

    @property
    def compressor_voltage(self) -> Optional[int]:
        """Supply voltage of the outdoor unit in Volts."""
        return self._compressor_voltage

    @property
    def indoor_coil_temperature(self) -> Optional[float]:
        """Indoor coil temperature in C — T2 sensor."""
        return self._indoor_coil_temperature

    @property
    def outdoor_coil_temperature(self) -> Optional[float]:
        """Outdoor coil temperature in C - T3 sensor."""
        return self._outdoor_coil_temperature

    @property
    def discharge_pipe_temperature(self) -> Optional[int]:
        """Discharge pipe temperature in C - TP sensor."""
        return self._discharge_pipe_temperature

    @property
    def target_indoor_fan_speed(self) -> Optional[int]:
        """Target indoor fan speed."""
        return self._target_indoor_fan_speed

    @property
    def indoor_fan_speed(self) -> Optional[int]:
        """Indoor fan speed in RPM."""
        return self._indoor_fan_speed

    @property
    def water_pump_running(self) -> Optional[bool]:
        """Condensate water pump is currently running."""
        return self._water_pump_running

    @property
    def outdoor_unit_power(self) -> Optional[float]:
        """Real-time power draw of the outdoor unit in Watts."""
        return self._outdoor_unit_power

    @property
    def defrost_active(self) -> Optional[bool]:
        return self._defrost_active

    @property
    def outdoor_fan_speed(self) -> Optional[int]:
        return self._outdoor_fan_speed

    @property
    def horizontal_louvers_angle(self) -> Optional[int]:
        return self._horizontal_louvers_angle

    @property
    def vertical_louvers_angle(self) -> Optional[int]:
        return self._vertical_louvers_angle

    @property
    def supports_out_silent(self) -> bool:
        return self._capabilities.has(AirConditioner.Capability.OUT_SILENT)

    @property
    def out_silent(self) -> Optional[bool]:
        return self._out_silent

    @out_silent.setter
    def out_silent(self, enabled: bool) -> None:
        self._out_silent = enabled
        self._updated_properties.add(PropertyId.OUT_SILENT)

    def to_dict(self) -> dict:
        return {**super().to_dict(), **{
            "power": self.power_state,
            "mode": self.operational_mode,
            "fan_speed": self.fan_speed,
            "swing_mode": self.swing_mode,
            "horizontal_swing_angle": self.horizontal_swing_angle,
            "vertical_swing_angle": self.vertical_swing_angle,
            "breezeless": self.breezeless,
            "breeze_away": self.breeze_away,
            "breeze_away_direction": self.breeze_away_direction,
            "breeze_mild": self.breeze_mild,
            "cascade_mode": self.cascade_mode,
            "fresh_air_fan_speed": self.fresh_air_fan_speed,
            "target_temperature": self.target_temperature,
            "indoor_temperature": self.indoor_temperature,
            "outdoor_temperature": self.outdoor_temperature,
            "target_humidity": self.target_humidity,
            "indoor_humidity": self.indoor_humidity,
            "eco": self.eco,
            "ieco": self.ieco,
            "turbo": self.turbo,
            "freeze_protection": self.freeze_protection,
            "sleep": self.sleep,
            "display_on": self.display_on,
            "sound": self.sound,
            "fahrenheit": self.fahrenheit,
            "filter_alert": self.filter_alert,
            "follow_me": self.follow_me,
            "purifier": self.purifier,
            "self_clean": self.self_clean_active,
            "total_energy_usage": self.get_total_energy_usage(),
            "current_energy_usage": self.get_current_energy_usage(),
            "real_time_power_usage": self.get_real_time_power_usage(),
            "rate_select": self.rate_select,
            "aux_mode": self.aux_mode,
            "error_code": self.error_code,
            "on_timer": self.on_timer,
            "off_timer": self.off_timer,
            "defrost": self.defrost_active,
            "out_silent": self.out_silent,
            "flash": self.flash,
            # Group 1 — outdoor unit performance
            "outdoor_fan_speed": self.outdoor_fan_speed,
            "target_compressor_frequency": self.target_compressor_frequency,
            "compressor_frequency": self.compressor_frequency,
            "compressor_current": self.compressor_current,
            "compressor_voltage": self.compressor_voltage,
            "indoor_coil_temperature": self.indoor_coil_temperature,
            "outdoor_coil_temperature": self.outdoor_coil_temperature,
            "discharge_pipe_temperature": self.discharge_pipe_temperature,
            # Group 2 — indoor unit fan data
            "target_indoor_fan_speed": self.target_indoor_fan_speed,
            "indoor_fan_speed": self.indoor_fan_speed,
            "water_pump_running": self.water_pump_running,
            # Group 7 — outdoor unit power
            "outdoor_unit_power": self.outdoor_unit_power,
            # Group 11 — louvers angles
            "horizontal_louvers_angle": self.horizontal_louvers_angle,
            "vertical_louvers_angle": self.vertical_louvers_angle,
        }}

    def capabilities_dict(self) -> dict:
        return {
            "min_target_temperature": self.min_target_temperature,
            "max_target_temperature": self.max_target_temperature,
            "supported_modes": self.supported_operation_modes,
            "supported_swing_modes": self.supported_swing_modes,
            "supported_fan_speeds": self.supported_fan_speeds,
            "supported_aux_modes": self.supported_aux_modes,
            "supported_rate_selects": self.supported_rate_selects,
            "additional_capabilities": list(self._capabilities.flags)
        }

    # Deprecated methods and properties
    @property
    @deprecated("supports_eco")
    def supports_eco_mode(self) -> bool:
        return self.supports_eco

    @property
    @deprecated("eco")
    def eco_mode(self) -> Optional[bool]:
        return self.eco

    @eco_mode.setter
    @deprecated("eco")
    def eco_mode(self, enabled: bool) -> None:
        self.eco = enabled

    @property
    @deprecated("supports_freeze_protection")
    def supports_freeze_protection_mode(self) -> bool:
        return self.supports_freeze_protection

    @property
    @deprecated("freeze_protection")
    def freeze_protection_mode(self) -> Optional[bool]:
        return self.freeze_protection

    @freeze_protection_mode.setter
    @deprecated("freeze_protection")
    def freeze_protection_mode(self, enabled: bool) -> None:
        self.freeze_protection = enabled

    @property
    @deprecated("sleep")
    def sleep_mode(self) -> Optional[bool]:
        return self.sleep

    @sleep_mode.setter
    @deprecated("sleep")
    def sleep_mode(self, enabled: bool) -> None:
        self.sleep = enabled

    @property
    @deprecated("supports_turbo")
    def supports_turbo_mode(self) -> bool:
        return self.supports_turbo

    @property
    @deprecated("turbo")
    def turbo_mode(self) -> Optional[bool]:
        return self.turbo

    @turbo_mode.setter
    @deprecated("turbo")
    def turbo_mode(self, enabled: bool) -> None:
        self.turbo = enabled

    @property
    @deprecated("", msg="Use format argument of get_*_energy_usage methods.")
    def use_alternate_energy_format(self) -> bool:
        return self._use_binary_energy

    @use_alternate_energy_format.setter
    @deprecated("", msg="Use format argument of get_*_energy_usage methods.")
    def use_alternate_energy_format(self, enable: bool) -> None:
        self._use_binary_energy = enable

    @property
    @deprecated("get_total_energy_usage()")
    def total_energy_usage(self) -> Optional[float]:
        format = AirConditioner.EnergyDataFormat.BINARY if self._use_binary_energy else AirConditioner.EnergyDataFormat.BCD
        return self._total_energy_usage[format]

    @property
    @deprecated("get_current_energy_usage()")
    def current_energy_usage(self) -> Optional[float]:
        format = AirConditioner.EnergyDataFormat.BINARY if self._use_binary_energy else AirConditioner.EnergyDataFormat.BCD
        return self._current_energy_usage[format]

    @property
    @deprecated("get_real_time_power_usage()")
    def real_time_power_usage(self) -> Optional[float]:
        format = AirConditioner.EnergyDataFormat.BINARY if self._use_binary_energy else AirConditioner.EnergyDataFormat.BCD
        return self._real_time_power_usage[format]

    @property
    @deprecated("supports_flash")
    def supports_flash_cool(self) -> bool:
        return self.supports_flash

    @property
    @deprecated("flash")
    def flash_cool(self) -> Optional[bool]:
        return self.flash

    @flash_cool.setter
    @deprecated("flash")
    def flash_cool(self, enabled: bool) -> None:
        self.flash = enabled

    @property
    @deprecated("sound")
    def beep(self) -> Optional[bool]:
        return self.sound

    @beep.setter
    @deprecated("sound")
    def beep(self, enabled: bool) -> None:
        self.sound = enabled
