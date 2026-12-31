from __future__ import annotations

import logging
import math
import struct
from collections import namedtuple
from enum import IntEnum
from typing import Any, Callable, Collection, Mapping, Optional, Union

import msmart.crc8 as crc8
from msmart.const import DeviceType, FrameType
from msmart.frame import Frame

_LOGGER = logging.getLogger(__name__)


class InvalidResponseException(Exception):
    pass


class ResponseId(IntEnum):
    PROPERTIES_ACK = 0xB0  # In response to property commands
    PROPERTIES = 0xB1
    CAPABILITIES = 0xB5
    STATE = 0xC0
    GROUP_DATA = 0xC1


class CapabilityId(IntEnum):
    SWING_UD_ANGLE = 0x0009
    SWING_LR_ANGLE = 0x000A
    SLEEP_CURVE_3D = 0x0011  # AKA "3D Power Saving"
    BREEZELESS = 0x0018  # AKA "No Wind Sense"
    SMART_EYE = 0x0030
    WIND_ON_ME = 0x0032  # AKA "Wind Straight"
    WIND_OFF_ME = 0x0033  # AKA "Wind Avoid"
    SELF_CLEAN = 0x0039  # AKA Active Clean
    _UNKNOWN = 0x0040  # Unknown ID from various logs
    BREEZE_AWAY = 0x0042  # AKA "Prevent Straight Wind"
    BREEZE_CONTROL = 0x0043  # AKA "FA No Wind Sense"
    RATE_SELECT = 0x0048
    FSU_SMART_COOL = 0x0049  # Floor-standing Unit, "Prevent Super Cool"
    FRESH_AIR = 0x004B
    PARENT_CONTROL = 0x0051  # ??
    BREEZE_AWAY_DIRECTION = 0x0058  # AKA "Prevent Straight Wind Select"
    CASCADE = 0x0059  # AKA "Wind Around"
    FSU_STERILIZE = 0x005A  # Floor-standing Unit
    FSU_AMBIENT_LIGHT = 0x005A  # Floor-standing Unit
    FLASH = 0x0067  # AKA "Jet Cool"
    CONTROL_HUMIDITY = 0x007C  # TODO differs from humidity how?
    GENTLE_WIND_SENSE = 0x0086
    FSU_COOL_POWER_SAVING = 0x0089  # Floor-standing Unit
    CONTINUOUS_WIND = 0x008C
    ICHECK = 0x0091  # Deprecated?
    AUX_FAN_SPEED_CONTROL = 0x0093  # AKA "Emergent Heat Wind"
    AUX_HEAT_FAN_SPEED_CONTROL = 0x0094  # AKA "Heat Ptc Wind"
    CVP = 0x0098  # ??
    NEW_WIND_SENSE = 0x00AA  # AKA "Argentina 35CB1 Breeze Away"
    PWHP_COMFORT = 0x00AD  # AKA "Packaged Window Heat Pump Comfort" ??
    TURBO_PLUS = 0x00B3  # AKA "Quick Cool Heat"
    SLEEP_CURVE_3D_OSD = 0x00C0  # AKA "Power Saving Screen"
    MEETING_MODE = 0x00C1  # ??
    BREEZE_AWAY_SPEED = 0x00CB  # AKA "Prevent Straight Wind Speed"
    # Portasplit outdoor silent mode AKA "Mute" TODO 3 possible levels: 1 Indoor, 2 Outdoor, 3 Both
    OUT_SILENT = 0x00CD
    # TODO indicates if fan speed is adjustable in fan mode
    FAN_MODE_SPEED_CONTROL = 0x00CE
    SMART_COOL_2 = 0x00D2  # AKA "Prevent Super Cool 2"
    IMAX_WIND = 0x00D3  # AKA "All Air"
    PRESET_IECO = 0x00E3
    EZ_INSTA_COOL = 0x00F6  # AKA "India EZ Project Insta Cool"
    EZ_REAL_TIME_POWER_DISPLAY = 0x00F7  # AKA "India EZ Project KW"
    FAN_SPEED_CONTROL = 0x0210
    PRESET_ECO = 0x0212
    PRESET_FREEZE_PROTECTION = 0x0213
    MODES = 0x0214
    SWING_MODES = 0x0215
    ENERGY = 0x0216  # AKA electricity
    FILTER_REMIND = 0x0217
    AUX_ELECTRIC_HEAT = 0x0219  # AKA PTC
    PRESET_TURBO = 0x021A
    FILTER_CHECK = 0x0221
    ANION = 0x021E
    HUMIDITY = 0x021F
    FAHRENHEIT = 0x0222
    DISPLAY_CONTROL = 0x0224
    TEMPERATURES = 0x0225
    SOUND = 0x022C
    MAIN_HORIZONTAL_GUIDE_STRIP = 0x0230  # ??
    SUP_HORIZONTAL_GUIDE_STRIP = 0x0231  # ??
    TWINS_MACHINE = 0x0232  # ??
    GUIDE_STRIP_TYPE = 0x0233  # ??
    BODY_CHECK = 0x0234  # ??


class PropertyId(IntEnum):
    SWING_UD_ANGLE = 0x0009
    SWING_LR_ANGLE = 0x000A
    INDOOR_HUMIDITY = 0x0015  # TODO Reference refers to a potential bug with this
    BREEZELESS = 0x0018  # AKA "No Wind Sense"
    BUZZER = 0x001A
    SELF_CLEAN = 0x0039
    BREEZE_AWAY = 0x0042  # AKA "Prevent Straight Wind"
    BREEZE_CONTROL = 0x0043  # AKA "FA No Wind Sense"
    RATE_SELECT = 0x0048
    FRESH_AIR = 0x004B
    BREEZE_AWAY_DIRECTION = 0x0058  # AKA "Prevent Straight Wind Select"
    CASCADE = 0x0059  # AKA "Wind Around"
    FLASH = 0x0067  # AKA "Jet Cool"
    OUT_SILENT = 0x00CD  # Portasplit outdoor silent mode
    IECO = 0x00E3
    ANION = 0x021E
    SOUND = 0x022C

    @property
    def _supported(self) -> bool:
        """Check if a property ID is supported/tested."""
        return self in [
            PropertyId.BREEZE_AWAY,
            PropertyId.BREEZE_AWAY_DIRECTION,
            PropertyId.BREEZE_CONTROL,
            PropertyId.BREEZELESS,
            PropertyId.BUZZER,
            PropertyId.CASCADE,
            PropertyId.FLASH,
            PropertyId.FRESH_AIR,
            PropertyId.IECO,
            PropertyId.OUT_SILENT,
            PropertyId.RATE_SELECT,
            PropertyId.SELF_CLEAN,
            PropertyId.SOUND,
            PropertyId.SWING_LR_ANGLE,
            PropertyId.SWING_UD_ANGLE,
        ]

    def decode(self, data: bytes) -> Any:
        """Decode raw property data into a convenient form."""
        if not self._supported:
            raise NotImplementedError(f"{repr(self)} decode is not supported.")

        if self in [PropertyId.BREEZELESS, PropertyId.FLASH, PropertyId.SELF_CLEAN, PropertyId.SOUND]:
            return bool(data[0])
        elif self == PropertyId.BREEZE_AWAY:
            return data[0] == 2
        elif self == PropertyId.BUZZER:
            return None  # Don't decode buzzer
        elif self == PropertyId.CASCADE:
            # data[0] - wind_around, data[1] - wind_around_ud
            return data[1] if data[0] else 0
        elif self == PropertyId.FRESH_AIR:
            # data[0] - power, data[1] - fan speed (0-100), data[2] - temperature
            return data[1] if data[0] else 0
        elif self == PropertyId.IECO:
            # data[0] - ieco_number, data[1] - ieco_switch
            return bool(data[1])
        elif self == PropertyId.OUT_SILENT:
            return data[0] == 3
        else:
            return data[0]

    def encode(self, *args, **kwargs) -> bytes:
        """Encode property into raw form."""
        if not self._supported:
            raise NotImplementedError(f"{repr(self)} encode is not supported.")

        if self == PropertyId.BREEZE_AWAY:
            return bytes([2 if args[0] else 1])
        elif self == PropertyId.CASCADE:
            # data[0] - wind_around, data[1] - wind_around_ud
            return bytes([1 if args[0] else 0, args[0]])
        elif self == PropertyId.FRESH_AIR:
            # data[0] - power, data[1] - fan speed (0-100), data[2] - fixed
            return bytes([1 if args[0] else 0, args[0], 0xFF])
        elif self == PropertyId.IECO:
            # ieco_frame, ieco_number, ieco_switch, ...
            return bytes([0, *args[0]]) + bytes(10)
        elif self == PropertyId.OUT_SILENT:
            return bytes([3 if args[0] else 0])
        else:
            return bytes(args[0:1])


class TemperatureType(IntEnum):
    UNKNOWN = 0
    INDOOR = 0x2
    OUTDOOR = 0x3


class Command(Frame):
    """Base class for AC commands."""

    CONTROL_SOURCE = 0x2  # App control

    _message_id = 0

    def __init__(self, frame_type: FrameType) -> None:
        super().__init__(DeviceType.AIR_CONDITIONER, frame_type)

    def tobytes(self, data: Union[bytes, bytearray] = bytes()) -> bytes:
        # Append message ID to payload
        # TODO Message ID in reference is just a random value
        payload = data + bytes([self._next_message_id()])

        # Append CRC
        return super().tobytes(payload + bytes([crc8.calculate(payload)]))

    def _next_message_id(self) -> int:
        Command._message_id += 1
        return Command._message_id & 0xFF


class GetCapabilitiesCommand(Command):
    """Command to query capabilities of the device."""

    def __init__(self, additional: bool = False) -> None:
        super().__init__(frame_type=FrameType.QUERY)

        self._additional = additional

    def tobytes(self) -> bytes:  # pyright: ignore[reportIncompatibleMethodOverride] # nopep8
        if not self._additional:
            # Get capabilities
            payload = bytes([0xB5, 0x01, 0x00])
        else:
            # Get more capabilities
            payload = bytes([0xB5, 0x01, 0x01, 0x1])
        return super().tobytes(payload)


class GetStateCommand(Command):
    """Command to query basic state of the device."""

    def __init__(self) -> None:
        super().__init__(frame_type=FrameType.QUERY)

        self.temperature_type = TemperatureType.INDOOR

    def tobytes(self) -> bytes:  # pyright: ignore[reportIncompatibleMethodOverride] # nopep8
        return super().tobytes(bytes([
            # Get state
            0x41,
            # Unknown
            0x81, 0x00, 0xFF, 0x03, 0xFF, 0x00,
            # Temperature request
            self.temperature_type,
            # Unknown
            0x00, 0x00, 0x00, 0x00,
            0x00, 0x00, 0x00, 0x00,
            0x00, 0x00, 0x00, 0x00,
            # Unknown
            0x03,
        ]))


class SetFollowMeTemperatureCommand(Command):
    """Command to report an external "Follow Me" temperature to the device."""

    def __init__(self) -> None:
        super().__init__(frame_type=FrameType.QUERY)

        self.beep_on = True
        self.temperature: Optional[float] = None

    def _encode_temperature(self, temperature: Optional[float]) -> int:
        """Encode a temperature to the device format (T * 2 + 50)."""
        if temperature is None:
            return 0xFF

        # Round to nearest 0.5 degree
        temperature = round(temperature * 2) / 2

        return int(temperature * 2 + 50) & 0xFF

    def tobytes(self) -> bytes:  # pyright: ignore[reportIncompatibleMethodOverride] # nopep8
        beep = 0x40 if self.beep_on else 0

        return super().tobytes(bytes([
            # Get state
            0x41,
            # Flags
            self.CONTROL_SOURCE | beep | 0x21,
            # Fixed
            0x00, 0xFF,
            # Follow me temperature
            0x01,
            # Temperature
            self._encode_temperature(self.temperature),
            # Unused
            0x00,
            0x00,
            0x00,
            0x00,
            0x00,
        ]))


class GetGroupDataCommand(Command):
    """Command to query group data from device."""

    def __init__(self, group: int) -> None:
        super().__init__(frame_type=FrameType.QUERY)

        self._group = group

    def tobytes(self) -> bytes:  # pyright: ignore[reportIncompatibleMethodOverride] # nopep8
        payload = bytearray(20)

        payload[0] = 0x41
        payload[1] = 0x21
        payload[2] = 0x01
        payload[3] = 0x40 | self._group

        return super().tobytes(payload)


class SetStateCommand(Command):
    """Command to set basic state of the device."""

    def __init__(self) -> None:
        super().__init__(frame_type=FrameType.CONTROL)

        self.beep_on = True
        self.power_on = False
        self.target_temperature = 25.0
        self.operational_mode = 0
        self.fan_speed = 0
        self.eco = True
        self.swing_mode = 0
        self.turbo = False
        self.fahrenheit = True
        self.sleep = False
        self.freeze_protection = False
        self.follow_me = False
        self.purifier = False
        self.target_humidity = 40
        self.aux_heat = False
        self.force_aux_heat = False
        self.independent_aux_heat = False

        # Relative countdown timers in minutes. 0 disables the timer.
        self.on_timer = 0
        self.off_timer = 0
        # "timingIsValid" flag (bit 7 of the fan-speed byte). The unit only
        # applies the on/off timer bytes in a frame when this bit is set. It
        # must be set whenever the timers are being changed (including cleared),
        # and left clear otherwise so a running countdown is not reset by an
        # unrelated control change.
        self.timer_valid = False

    @staticmethod
    def _encode_timer(minutes: int) -> tuple[int, int]:
        """Encode a relative countdown timer into its timer byte and sub-15-minute remainder.

        Returns a tuple of (timer_byte, remainder_minutes). A value of 0 (or less)
        disables the timer (0x7F) and yields a 0 remainder. The remainder (0-14) is
        the minute part not captured by the quarter-hour step, and is used to build
        the shared minutes byte.
        """
        if minutes <= 0:
            return 0x7F, 0

        # Hours use a 5-bit field, so clamp to the maximum representable value
        minutes = min(minutes, 24 * 60)

        hours = minutes // 60
        step = (minutes % 60) // 15  # Quarter hours, 0-3
        remainder = (minutes % 60) % 15  # 0-14

        # Bit 7 enables the timer, bits 2-6 hold the hours, bits 0-1 the quarter hours
        timer_byte = 0x80 | (hours << 2) | step
        return timer_byte, remainder

    def tobytes(self) -> bytes:  # pyright: ignore[reportIncompatibleMethodOverride] # nopep8
        # Build beep and power status bytes
        beep = 0x40 if self.beep_on else 0
        power = 0x1 if self.power_on else 0

        # Get integer and fraction components of target temp
        fractional_temp, integral_temp = math.modf(self.target_temperature)
        integral_temp = int(integral_temp)

        if 17 <= integral_temp <= 30:
            # Use primary method
            temperature = (integral_temp - 16) & 0xF
            temperature_alt = 0
        else:
            # Out of range, use alternate method
            # TODO additional range possible according to Lua code
            temperature = 0
            temperature_alt = (integral_temp - 12) & 0x1F

        # Set half degree bit
        temperature |= 0x10 if (fractional_temp > 0) else 0

        mode = (self.operational_mode & 0x7) << 5

        # Build swing mode byte
        swing_mode = 0x30 | (self.swing_mode & 0x3F)

        # Build eco mode, purifier, and aux heat byte
        eco = 0x80 if self.eco else 0
        purifier = 0x20 if self.purifier else 0
        aux_heat = 0x08 if self.aux_heat else 0
        force_aux_heat = 0x10 if self.force_aux_heat else 0

        # Build sleep, turbo and fahrenheit byte
        sleep = 0x01 if self.sleep else 0
        turbo = 0x02 if self.turbo else 0
        fahrenheit = 0x04 if self.fahrenheit else 0

        # Build alternate turbo byte
        turbo_alt = 0x20 if self.turbo else 0
        follow_me = 0x80 if self.follow_me else 0

        # Build target humidity byte
        humidity = self.target_humidity & 0x7F

        # Build freeze protection byte
        freeze_protect = 0x80 if self.freeze_protection else 0

        # Build independent aux heat
        independent_aux_heat = 0x08 if self.independent_aux_heat else 0

        # Build relative countdown timer bytes
        on_timer_byte, on_timer_remainder = self._encode_timer(self.on_timer)
        off_timer_byte, off_timer_remainder = self._encode_timer(
            self.off_timer)
        # Shared minutes byte stores the inverted remainder in each nibble
        timer_minutes = ((15 - on_timer_remainder) <<
                         4) | (15 - off_timer_remainder)

        return super().tobytes(bytes([
            # Set state
            0x40,
            # Beep and power state
            self.CONTROL_SOURCE | beep | power,
            # Temperature and operational mode
            temperature | mode,
            # Fan speed, with the timingIsValid flag in bit 7. Without this bit
            # set the unit ignores the on/off timer bytes below.
            (0x80 if self.timer_valid else 0) | (self.fan_speed & 0x7F),
            # Timer (power-on, power-off, shared sub-15-minute remainder)
            on_timer_byte, off_timer_byte, timer_minutes,
            # Swing mode
            swing_mode,
            # Follow me and alternate turbo mode
            follow_me | turbo_alt,
            # ECO mode, purifier/anion, and aux heat
            eco | purifier | force_aux_heat | aux_heat,
            # Sleep mode, turbo mode and fahrenheit
            sleep | turbo | fahrenheit,
            # Unknown
            0x00, 0x00, 0x00, 0x00,
            0x00, 0x00, 0x00,
            # Alternate temperature
            temperature_alt,
            # Target humidity
            humidity,
            # Unknown
            0x00,
            # Frost/freeze protection
            freeze_protect,
            # Independent aux heat
            independent_aux_heat,
            # Unknown
            0x00,
        ]))


class ToggleDisplayCommand(Command):
    """Command to toggle the LED display of the device."""

    def __init__(self) -> None:
        # For whatever reason, toggle display uses a request type...
        super().__init__(frame_type=FrameType.QUERY)

        self.beep_on = True

    def tobytes(self) -> bytes:  # pyright: ignore[reportIncompatibleMethodOverride] # nopep8
        # Set beep bit
        beep = 0x40 if self.beep_on else 0

        return super().tobytes(bytes([
            # Get state
            0x41,
            # Beep and other flags
            self.CONTROL_SOURCE | beep,
            # Unknown
            0x00, 0xFF, 0x02,
            0x00, 0x02, 0x00, 0x00,
            0x00, 0x00, 0x00, 0x00,
            0x00, 0x00, 0x00, 0x00,
            0x00, 0x00, 0x00, 0x00,
        ]))


class GetPropertiesCommand(Command):
    """Command to query specific properties from the device."""

    def __init__(self, props: Collection[PropertyId]) -> None:
        super().__init__(frame_type=FrameType.QUERY)

        self._properties = props

    def tobytes(self) -> bytes:  # pyright: ignore[reportIncompatibleMethodOverride] # nopep8
        payload = bytearray([
            0xB1,  # Property request
            len(self._properties),
        ])

        for prop in self._properties:
            payload += struct.pack("<H", prop)

        return super().tobytes(payload)


class SetPropertiesCommand(Command):
    """Command to set specific properties of the device."""

    def __init__(self, props: Mapping[PropertyId, Union[int, bool]]) -> None:
        super().__init__(frame_type=FrameType.CONTROL)

        self._properties = props

    def tobytes(self) -> bytes:  # pyright: ignore[reportIncompatibleMethodOverride] # nopep8
        payload = bytearray([
            0xB0,  # Property request
            len(self._properties),
        ])

        for prop, value in self._properties.items():
            payload += struct.pack("<H", prop)

            # Encode property value to bytes
            value = prop.encode(value)

            payload += bytes([len(value)])
            payload += value

        return super().tobytes(payload)


class Response():
    """Base class for AC responses."""

    def __init__(self, payload: memoryview) -> None:
        # Set ID and copy the payload
        self._id = payload[0]
        self._payload = bytes(payload)

    def __str__(self) -> str:
        return self.payload.hex()

    @property
    def id(self) -> int:
        return self._id

    @property
    def payload(self) -> bytes:
        return self._payload

    @classmethod
    def validate(cls, payload: memoryview) -> None:
        """Validate a response by checking the frame checksum and payload CRC."""

        # Some devices use a CRC others seem to use a 2nd checksum
        payload_crc = crc8.calculate(payload[0:-1])
        payload_checksum = Frame.checksum(payload[0:-1])
        if payload_crc != payload[-1] and payload_checksum != payload[-1]:
            raise InvalidResponseException(
                f"Payload '{payload.hex()}' failed CRC and checksum. Received: 0x{payload[-1]:X}, Expected: 0x{payload_crc:X} or 0x{payload_checksum:X}.")

    @classmethod
    def construct(cls, frame: bytes) -> Response:
        """Construct a response object from raw data."""

        # Build a memoryview of the frame for zero-copy slicing
        with memoryview(frame) as frame_mv:
            # Validate the frame
            Frame.validate(frame_mv, DeviceType.AIR_CONDITIONER)

            # Default to base class
            response_class = Response

            # Fetch the appropriate response class from the ID
            frame_type = frame_mv[9]
            response_id = frame_mv[10]
            if response_id == ResponseId.STATE:
                response_class = StateResponse
            elif response_id == ResponseId.CAPABILITIES and frame_type == FrameType.QUERY:
                # Some devices have unsolicited "capabilities" responses with a frame type of 0x5
                response_class = CapabilitiesResponse
            elif response_id in [ResponseId.PROPERTIES, ResponseId.PROPERTIES_ACK]:
                response_class = PropertiesResponse
            elif response_id == ResponseId.GROUP_DATA:
                # Response type depends on an additional "group" byte
                group = frame_mv[13] & 0xF
                if group == 1:
                    response_class = Group1Response
                elif group == 2:
                    response_class = Group2Response
                elif group == 4:
                    response_class = Group4Response
                elif group == 5:
                    response_class = Group5Response
                elif group == 7:
                    response_class = Group7Response
                elif group == 11:
                    response_class = Group11Response

            # Validate the payload CRC
            # ...except for properties which certain devices send invalid CRCs
            if response_class != PropertiesResponse:
                Response.validate(frame_mv[10:-1])

            # Build the response
            return response_class(frame_mv[10:-2])


class CapabilitiesResponse(Response):
    """Response to capabilities query."""

    def __init__(self, payload: memoryview) -> None:
        super().__init__(payload)

        self._capabilities = {}
        self._additional_capabilities = False

        self._parse_capabilities(payload)

    @property
    def raw_capabilities(self) -> Mapping[str, Any]:
        return self._capabilities

    def _parse_capabilities(self, payload: memoryview) -> None:
        # Clear existing capabilities
        self._capabilities.clear()

        # Define some local functions to parse capability values
        def get_value(w) -> Callable[[memoryview], bool]:
            return lambda v: v[0] == w

        def any_of(w) -> Callable[[memoryview], bool]:
            return lambda v: v[0] in w

        # Define a named tuple that represents a decoder
        reader = namedtuple("decoder", "name read")

        # Create a map of capability ID to decoders
        capability_readers = {
            CapabilityId.ANION: reader("anion", get_value(1)),
            CapabilityId.AUX_ELECTRIC_HEAT: reader("aux_electric_heat", get_value(1)),
            CapabilityId.AUX_FAN_SPEED_CONTROL: reader("aux_fan_speed", get_value(1)),
            CapabilityId.AUX_HEAT_FAN_SPEED_CONTROL: reader("aux_heat_fan_speed", get_value(1)),
            CapabilityId.BREEZE_AWAY: reader("breeze_away", get_value(1)),
            CapabilityId.BREEZE_AWAY_DIRECTION: reader("breeze_away_direction", any_of([1, 2, 3])),
            CapabilityId.BREEZE_CONTROL: reader("breeze_control", get_value(1)),
            CapabilityId.BREEZELESS: reader("breezeless", get_value(1)),
            CapabilityId.SOUND:  reader("sound", get_value(1)),
            CapabilityId.CASCADE:  reader("cascade", get_value(1)),
            CapabilityId.DISPLAY_CONTROL: reader("display_control", any_of([1, 2, 100])),
            CapabilityId.ENERGY: [
                reader("energy_stats", any_of([2, 3, 4, 5])),
                reader("energy_setting", any_of([3, 5])),
                reader("energy_bcd", any_of([2, 3])),
            ],
            CapabilityId.FAHRENHEIT: reader("fahrenheit", get_value(0)),
            CapabilityId.FAN_SPEED_CONTROL: [
                reader("fan_silent", any_of([6, 9])),
                reader("fan_low", any_of([3, 4, 5, 6, 7, 9])),
                reader("fan_medium", any_of([5, 6, 7])),
                reader("fan_high", any_of([3, 4, 5, 6, 7, 9])),
                reader("fan_auto", any_of([4, 5, 6, 9])),
                reader("fan_custom", get_value(1)),
            ],
            CapabilityId.FILTER_REMIND: [
                reader("filter_notice", any_of([1, 2, 4])),
                reader("filter_clean", any_of([3, 4])),
            ],
            CapabilityId.FLASH: reader("flash", any_of([1, 2, 3, 4])),
            CapabilityId.FRESH_AIR: reader("fresh_air", get_value(1)),
            CapabilityId.HUMIDITY:
            [
                reader("humidity_auto_set", any_of([1, 2])),
                reader("humidity_manual_set", any_of([2, 3])),
            ],
            CapabilityId.MODES: [
                reader("heat_mode",
                       any_of([1, 2, 4, 6, 7, 9, 10, 11, 12, 13])),
                reader("cool_mode",
                       any_of([0, 1, 3, 4, 5, 6, 7, 8, 9, 11, 13, 14, 15])),
                reader("dry_mode",
                       any_of([0, 1, 5, 6, 9, 11, 13, 14, 15])),
                reader("auto_mode",
                       any_of([0, 1, 2, 7, 8, 9, 13, 14])),
                reader("aux_heat_mode",
                       get_value(9)),  # Heat & Aux
                reader("aux_mode",
                       any_of([9, 10, 11, 13, 14, 15])),  # Aux only
            ],
            CapabilityId.OUT_SILENT: reader("out_silent", any_of([1, 3])),
            CapabilityId.PRESET_ECO: reader("eco", any_of([1, 2])),
            CapabilityId.PRESET_FREEZE_PROTECTION: reader("freeze_protection", get_value(1)),
            CapabilityId.PRESET_IECO: [
                # 1,3,8 - Cool, 3,4,8 - Heat, 8 = ECOMaster
                reader("ieco", lambda v: v[0]),
                # 1,2,8 - Cool, 2,3,8 - Heat, 8 = ECOMaster
                reader("ieco_end", lambda v: v[1] if len(v) > 1 else None)
            ],
            CapabilityId.PRESET_TURBO:  [
                reader("turbo_heat", any_of([1, 3])),
                reader("turbo_cool", any_of([0, 1])),
            ],
            CapabilityId.RATE_SELECT:  [
                reader("rate_select_2_level",
                       get_value(1)),  # Gear
                reader("rate_select_5_level",
                       any_of([2, 3])),  # Genmode and Gear5
            ],
            CapabilityId.SELF_CLEAN:  reader("self_clean", get_value(1)),
            CapabilityId.SMART_EYE:  reader("smart_eye", get_value(1)),
            CapabilityId.SWING_LR_ANGLE: reader("swing_horizontal_angle", get_value(1)),
            CapabilityId.SWING_UD_ANGLE: reader("swing_vertical_angle", get_value(1)),
            CapabilityId.SWING_MODES: [
                reader("swing_horizontal", any_of([1, 3])),
                reader("swing_vertical", any_of([0, 1])),
            ],
            # CapabilityId.TEMPERATURES too complex to be handled here
            CapabilityId.WIND_OFF_ME:  reader("wind_off_me", get_value(1)),
            CapabilityId.WIND_ON_ME:  reader("wind_on_me", get_value(1)),
            # CapabilityId._UNKNOWN is a special case
        }

        count = payload[1]
        caps = payload[2:]

        # Loop through each capability
        for _ in range(0, count):
            # Stop if out of data
            if len(caps) < 3:
                break

            # Skip empty capabilities
            size = caps[2]
            if size == 0:
                caps = caps[3:]
                continue

            # Unpack 16 bit ID
            (raw_id, ) = struct.unpack("<H", caps[0:2])

            # Get value
            value = caps[3:3+size]

            # Covert ID to enumerate type
            try:
                capability_id = CapabilityId(raw_id)
            except ValueError:
                _LOGGER.info(
                    "Unknown capability ID: 0x%04X, Size: %d, Value: %s.", raw_id, size, value.hex())
                # Advanced to next capability
                caps = caps[3+size:]
                continue

            # Log all known capabilities
            _LOGGER.debug("Capability %r, Size: %d, Value: %s.",
                          capability_id, size, value.hex())

            # Apply predefined capability reader if it exists
            if capability_id in capability_readers:
                # Local function to apply a reader
                def apply(d, v) -> dict[str, Any]:
                    if (result := d.read(v)) is not None:
                        return {d.name: result}
                    return {}

                reader = capability_readers[capability_id]
                if isinstance(reader, list):
                    # Apply each reader in the list
                    for r in reader:
                        self._capabilities.update(apply(r, value))
                else:
                    # Apply the single reader
                    self._capabilities.update(apply(reader, value))

            elif capability_id == CapabilityId.TEMPERATURES:
                # Skip if capability size is too small
                if size < 6:
                    continue

                self._capabilities["cool_min_temperature"] = caps[3] * 0.5
                self._capabilities["cool_max_temperature"] = caps[4] * 0.5
                self._capabilities["auto_min_temperature"] = caps[5] * 0.5
                self._capabilities["auto_max_temperature"] = caps[6] * 0.5
                self._capabilities["heat_min_temperature"] = caps[7] * 0.5
                self._capabilities["heat_max_temperature"] = caps[8] * 0.5

                # TODO The else of this condition is commented out in reference code
                self._capabilities["decimals"] = (
                    caps[9] if size > 6 else caps[2]) != 0

            elif capability_id == CapabilityId._UNKNOWN:
                # Suppress warnings from unknown capability
                _LOGGER.debug(
                    "Ignored unknown capability %r.", capability_id)

            else:
                _LOGGER.info(
                    "Unsupported capability %r.", capability_id)

            # Advanced to next capability
            caps = caps[3+size:]

        # Check if there are additional capabilities
        if len(caps) > 1:
            self._additional_capabilities = bool(caps[-2])

    def _get_fan_speed(self, speed) -> bool:
        # If any fan_ capability was received, check against them
        if any(k.startswith("fan_") for k in self._capabilities):
            # Assume that a fan capable of custom speeds is capable of any speed
            return self._capabilities.get(f"fan_{speed}", False) or self._capabilities.get("fan_custom", False)

        # Otherwise return a default set for devices that don't send the capability
        return speed in ["low", "medium", "high", "auto"]

    def merge(self, other: CapabilitiesResponse) -> None:
        # Add other's capabilities to ours
        self._capabilities.update(other._capabilities)

    @property
    def additional_capabilities(self) -> bool:
        return self._additional_capabilities

    @property
    def anion(self) -> bool:
        return self._capabilities.get("anion", False)

    # TODO rethink these properties for fan speed, operation mode and swing mode
    # Surely there's a better way than define props for each possible cap
    @property
    def fan_silent(self) -> bool:
        return self._get_fan_speed("silent")

    @property
    def fan_low(self) -> bool:
        return self._get_fan_speed("low")

    @property
    def fan_medium(self) -> bool:
        return self._get_fan_speed("medium")

    @property
    def fan_high(self) -> bool:
        return self._get_fan_speed("high")

    @property
    def fan_auto(self) -> bool:
        return self._get_fan_speed("auto")

    @property
    def fan_custom(self) -> bool:
        return self._capabilities.get("fan_custom", False)

    @property
    def breeze_away(self) -> bool:
        return self._capabilities.get("breeze_away", False)

    @property
    def breeze_away_direction(self) -> bool:
        return self._capabilities.get("breeze_away_direction", False)

    @property
    def breeze_control(self) -> bool:
        return self._capabilities.get("breeze_control", False)

    @property
    def breezeless(self) -> bool:
        return self._capabilities.get("breezeless", False)

    @property
    def cascade(self) -> bool:
        return self._capabilities.get("cascade", False)

    @property
    def flash(self) -> bool:
        return self._capabilities.get("flash", False)

    @property
    def fresh_air(self) -> bool:
        return self._capabilities.get("fresh_air", False)

    @property
    def sound(self) -> bool:
        return self._capabilities.get("sound", False)

    @property
    def swing_horizontal_angle(self) -> bool:
        return self._capabilities.get("swing_horizontal_angle", False)

    @property
    def swing_vertical_angle(self) -> bool:
        return self._capabilities.get("swing_vertical_angle", False)

    @property
    def swing_horizontal(self) -> bool:
        return self._capabilities.get("swing_horizontal", False)

    @property
    def swing_vertical(self) -> bool:
        return self._capabilities.get("swing_vertical", False)

    @property
    def swing_both(self) -> bool:
        return self.swing_vertical and self.swing_horizontal

    @property
    def dry_mode(self) -> bool:
        return self._capabilities.get("dry_mode", False)

    @property
    def cool_mode(self) -> bool:
        return self._capabilities.get("cool_mode", False)

    @property
    def heat_mode(self) -> bool:
        return self._capabilities.get("heat_mode", False)

    @property
    def auto_mode(self) -> bool:
        return self._capabilities.get("auto_mode", False)

    @property
    def aux_heat_mode(self) -> bool:
        return self._capabilities.get("aux_heat_mode", False)

    @property
    def aux_mode(self) -> bool:
        return self._capabilities.get("aux_mode", False)

    @property
    def aux_electric_heat(self) -> bool:
        # TODO How does electric aux heat differ from aux mode?
        return self._capabilities.get("aux_electric_heat", False)

    @property
    def eco(self) -> bool:
        return self._capabilities.get("eco", False)

    @property
    def ieco_cool(self) -> bool:
        ieco = self._capabilities.get("ieco", 0)
        ieco_end = self._capabilities.get("ieco_end", 0)
        return ieco in [1, 3, 8] or ieco_end in [1, 2, 8]

    @property
    def ieco_heat(self) -> bool:
        ieco = self._capabilities.get("ieco", 0)
        ieco_end = self._capabilities.get("ieco_end", 0)
        return ieco in [3, 4, 8] or ieco_end in [2, 3, 8]

    @property
    def ieco_number(self) -> int:
        # iECO "number" is based on iECO end capability
        ieco_end = self._capabilities.get("ieco_end", 0)
        if ieco_end == 8:
            return 8  # ECOMaster
        if ieco_end in [1, 2, 3]:
            return 3

        return 1

    @property
    def turbo_cool(self) -> bool:
        return self._capabilities.get("turbo_cool", False)

    @property
    def turbo_heat(self) -> bool:
        return self._capabilities.get("turbo_heat", False)

    @property
    def freeze_protection(self) -> bool:
        return self._capabilities.get("freeze_protection", False)

    @property
    def display_control(self) -> bool:
        return self._capabilities.get("display_control", False)

    @property
    def filter_reminder(self) -> bool:
        # TODO unsure of difference between filter_notice and filter_clean
        return self._capabilities.get("filter_notice", False)

    @property
    def min_temperature(self) -> int:
        mode = ["cool", "auto", "heat"]
        return min([self._capabilities.get(f"{m}_min_temperature", 16) for m in mode])

    @property
    def max_temperature(self) -> int:
        mode = ["cool", "auto", "heat"]
        return max([self._capabilities.get(f"{m}_max_temperature", 30) for m in mode])

    @property
    def energy_stats(self) -> bool:
        return self._capabilities.get("energy_stats", False)

    @property
    def humidity(self) -> bool:
        # TODO Unsure the difference between these two
        return (self._capabilities.get("humidity_auto_set", False)
                or self._capabilities.get("humidity_manual_set", False))

    @property
    def target_humidity(self) -> bool:
        return self._capabilities.get("humidity_manual_set", False)

    @property
    def self_clean(self) -> bool:
        return self._capabilities.get("self_clean", False)

    @property
    def rate_select_levels(self) -> Optional[int]:
        if self._capabilities.get("rate_select_5_level", False):
            return 5
        elif self._capabilities.get("rate_select_2_level", False):
            return 2

        return None

    @property
    def out_silent(self) -> bool:
        return self._capabilities.get("out_silent", False)


class StateResponse(Response):
    """Response to state query."""

    def __init__(self, payload: memoryview) -> None:
        super().__init__(payload)

        self.power_on = None
        self.target_temperature = None
        self.operational_mode = None
        self.fan_speed = None
        self.swing_mode = None
        self.turbo = None
        self.eco = None
        self.sleep = None
        self.fahrenheit = None
        self.indoor_temperature = None
        self.outdoor_temperature = None
        self.filter_alert = None
        self.display_on = None
        self.freeze_protection = None
        self.follow_me = None
        self.purifier = None
        self.target_humidity = None
        self.aux_heat = None
        self.independent_aux_heat = None
        self.error_code = None

        # Relative countdown timers in minutes. 0 indicates the timer is disabled.
        self.on_timer = 0
        self.off_timer = 0

        self._parse(payload)

    @staticmethod
    def _decode_timer(timer_byte: int, remainder: int) -> int:
        """Decode a timer byte and its sub-15-minute remainder into minutes.

        Returns 0 when the timer is disabled (enable bit not set). Inverse of
        SetStateCommand._encode_timer.
        """
        # Bit 7 enables the timer. 0x7F in the remaining bits means no time is set.
        if not (timer_byte & 0x80) or timer_byte == 0xFF:
            return 0

        hours = (timer_byte & 0x7C) >> 2
        step = timer_byte & 0x3  # Quarter hours, 0-3
        minutes = 15 - (remainder & 0xF)  # Inverted remainder, 0-14

        return hours * 60 + step * 15 + minutes

    def _parse_temperature(self, data: int, decimals: float, fahrenheit: bool) -> Optional[float]:
        """Parse a temperature value from the payload using additional precision bits as needed."""
        if data == 0xFF:
            return None

        # Temperature parsing lifted from https://github.com/dudanov/MideaUART
        temperature = (data - 50) / 2

        # In Celsius, use additional precision from decimals if present
        if not fahrenheit and decimals:
            return int(temperature) + (decimals if temperature >= 0 else -decimals)

        if decimals >= 0.5:
            return int(temperature) + (0.5 if temperature >= 0 else -0.5)

        return temperature

    def _parse(self, payload: memoryview) -> None:
        """Parse the state response payload."""

        self.power_on = bool(payload[1] & 0x1)
        # self.imode_resume = payload[1] & 0x4
        # self.timer_mode = (payload[1] & 0x10) > 0
        # self.appliance_error = (payload[1] & 0x80) > 0

        # Unpack target temp and mode byte
        self.target_temperature = (payload[2] & 0xF) + 16.0
        self.target_temperature += 0.5 if payload[2] & 0x10 else 0.0
        self.operational_mode = (payload[2] >> 5) & 0x7

        # Fan speed
        # Fan speed can be auto = 102, or value from 0 - 100
        # On my unit, Low == 40 (LED < 40), Med == 60 (LED < 60), High == 100 (LED < 100)
        self.fan_speed = payload[3] & 0x7F

        # Relative countdown timers. The shared minutes byte stores the inverted
        # power-on remainder in the high nibble and power-off remainder in the low nibble.
        self.on_timer = self._decode_timer(
            payload[4], (payload[6] & 0xF0) >> 4)
        self.off_timer = self._decode_timer(payload[5], payload[6] & 0xF)

        # Swing mode
        self.swing_mode = payload[7] & 0xF

        # self.cozy_sleep = payload[8] & 0x03
        # self.save = (payload[8] & 0x08) > 0
        # self.low_frequency_fan = (payload[8] & 0x10) > 0
        self.turbo = bool(payload[8] & 0x20)
        self.independent_aux_heat = bool(payload[8] & 0x40)
        self.follow_me = bool(payload[8] & 0x80)

        self.eco = bool(payload[9] & 0x10)
        self.purifier = bool(payload[9] & 0x20)
        # self.child_sleep = (payload[9] & 0x01) > 0
        # self.exchange_air = (payload[9] & 0x02) > 0
        # self.dry_clean = (payload[9] & 0x04) > 0
        self.aux_heat = bool(payload[9] & 0x08)
        # self.temp_unit = (payload[9] & 0x80) > 0

        self.sleep = bool(payload[10] & 0x1)
        self.turbo |= bool(payload[10] & 0x2)
        self.fahrenheit = bool(payload[10] & 0x4)
        # self.catch_cold = (payload[10] & 0x08) > 0
        # self.night_light = (payload[10] & 0x10) > 0
        # self.peak_elec = (payload[10] & 0x20) > 0
        # self.natural_fan = (payload[10] & 0x40) > 0

        # Decode temperatures using additional precision bits
        self.indoor_temperature = self._parse_temperature(
            payload[11], (payload[15] & 0xF) / 10, self.fahrenheit)
        self.outdoor_temperature = self._parse_temperature(
            payload[12], (payload[15] >> 4) / 10, self.fahrenheit)

        # Decode alternate target temperature
        target_temperature_alt = payload[13] & 0x1F
        if target_temperature_alt != 0:
            # TODO additional range possible according to Lua code
            self.target_temperature = target_temperature_alt + 12
            self.target_temperature += 0.5 if payload[2] & 0x10 else 0.0

        self.filter_alert = bool(payload[13] & 0x20)

        self.display_on = (payload[14] != 0x70)

        self.error_code = payload[16]

        if len(payload) < 20:
            return

        self.target_humidity = payload[19] & 0x7F

        if len(payload) < 22:
            return

        self.freeze_protection = bool(payload[21] & 0x80)


class PropertiesResponse(Response):
    """Response to properties query."""

    def __init__(self, payload: memoryview) -> None:
        super().__init__(payload)

        self._properties = {}

        self._parse(payload)

    def _parse(self, payload: memoryview) -> None:
        # Clear existing properties
        self._properties.clear()

        count = payload[1]
        props = payload[2:]

        # Loop through each property
        for _ in range(0, count):
            # Stop if out of data
            if len(props) < 4:
                break

            # Skip empty properties
            size = props[3]
            if size == 0:
                props = props[4:]
                continue

            # Unpack 16 bit ID
            (raw_id, ) = struct.unpack("<H", props[0:2])

            # Covert ID to enumerate type
            try:
                property = PropertyId(raw_id)
            except ValueError:
                _LOGGER.warning(
                    "Unknown property ID 0x%04X, Size: %d.", raw_id, size)
                # Advanced to next property
                props = props[4+size:]
                continue

            # Check execution result and log any errors
            error = props[2] & 0x10
            if error:
                _LOGGER.error(
                    "Property %r failed, Result: 0x%02X.", property, props[2])

            # Parse the property
            try:
                if (value := property.decode(props[4:])) is not None:
                    self._properties.update({property: value})
            except NotImplementedError:
                _LOGGER.warning(
                    "Unsupported property %r, Size: %d.", property, size)

            # Advanced to next property
            props = props[4+size:]

    def get_property(self, id: PropertyId) -> Optional[Any]:
        return self._properties.get(id, None)


class Group1Response(Response):
    """Group 1 response — outdoor unit performance data.

    Contains compressor frequency, current, voltage and
    refrigerant circuit temperatures from the outdoor unit.
    """

    def __init__(self, payload: memoryview) -> None:
        super().__init__(payload)

        # Outdoor unit electrical data
        self.target_compressor_frequency: Optional[int] = None
        self.compressor_frequency: Optional[int] = None
        self.compressor_current: Optional[int] = None
        self.compressor_voltage: Optional[int] = None

        # Refrigerant circuit temperatures
        # T1: indoor ambient
        self.indoor_temperature: Optional[float] = None
        # T2: indoor coil
        self.indoor_coil_temperature: Optional[float] = None
        # T3: outdoor coil
        self.outdoor_coil_temperature: Optional[float] = None
        # T4: outdoor ambient temperature
        self.outdoor_temperature: Optional[float] = None
        # TP: discharge pipe temperature (compressor outlet)
        self.discharge_pipe_temperature: Optional[int] = None

        self._parse(payload)

    def _parse(self, payload: memoryview) -> None:
        self.compressor_frequency = payload[4]
        self.target_compressor_frequency = payload[5]
        self.compressor_current = payload[7]
        self.compressor_voltage = payload[8]

        # T1/T2 use offset 30: (raw - 30) / 2
        self.indoor_temperature = (payload[10] - 30) / 2
        self.indoor_coil_temperature = (payload[11] - 30) / 2
        # T3/T4 use offset 50: (raw - 50) / 2
        self.outdoor_coil_temperature = (payload[12] - 50) / 2
        self.outdoor_temperature = (payload[13] - 50) / 2
        # TP: raw temperature in C
        self.discharge_pipe_temperature = payload[14]


class Group2Response(Response):
    """Group 2 response — indoor unit fan data.

    Contains the actual indoor fan speed (RPM-equivalent).
    """

    def __init__(self, payload: memoryview) -> None:
        super().__init__(payload)

        self.target_indoor_fan_speed: Optional[int] = None
        self.indoor_fan_speed: Optional[int] = None
        self.water_pump_running: Optional[bool] = None

        self._parse(payload)

    def _parse(self, payload: memoryview) -> None:
        # Raw value * 8 gives the fan speed in RPM-equivalent units
        self.target_indoor_fan_speed = payload[4] * 8
        self.indoor_fan_speed = payload[5] * 8

        # Bit 4 of byte 8 indicates the condensate water pump state.
        # This could also be the physical float switch (tank full) triggering the pump.
        self.water_pump_running = bool(payload[8] & 0x10)


class Group4Response(Response):
    """Response to a Group data 4 (energy usage) command."""

    def __init__(self, payload: memoryview) -> None:
        super().__init__(payload)

        self.total_energy = None
        self.current_energy = None
        self.real_time_power = None

        self.total_energy_binary = None
        self.current_energy_binary = None
        self.real_time_power_binary = None

        self._parse(payload)

    def _parse(self, payload: memoryview) -> None:
        def decode_bcd(d: int) -> int:
            return 10 * (d >> 4) + (d & 0xF)

        def parse_energy(d: bytes) -> tuple[float, float]:
            bcd = (10000 * decode_bcd(d[0]) +
                   100 * decode_bcd(d[1]) +
                   1 * decode_bcd(d[2]) +
                   0.01 * decode_bcd(d[3]))
            binary = ((d[0] << 24) +
                      (d[1] << 16) +
                      (d[2] << 8) +
                      d[3]) / 10
            return bcd, binary

        def parse_power(d: bytes) -> tuple[float, float]:
            bcd = (1000 * decode_bcd(d[0]) +
                   10 * decode_bcd(d[1]) +
                   0.1 * decode_bcd(d[2]))
            binary = ((d[0] << 16) +
                      (d[1] << 8) +
                      d[2]) / 10
            return bcd, binary

        # Lua reference decodes real time power field in BCD and binary form
        # JS reference decodes multiple energy/power fields in BCD only.

        # Total energy in bytes 4 - 7
        total_energy_bcd, total_energy_binary = parse_energy(
            payload[4:8])

        # JS reference decodes bytes 8 - 11 as "total running energy"
        # Older JS does not decode these bytes, and sample payloads contain bogus data

        # Current run energy consumption bytes 12 - 15
        current_energy_bcd, current_energy_binary = parse_energy(
            payload[12:16])

        # Real time power usage bytes 16 - 18
        real_time_power_bcd, real_time_power_binary = parse_power(
            payload[16:19])

        # Assume energy monitoring is valid if at least one stat is non zero
        valid = total_energy_bcd or current_energy_bcd or real_time_power_bcd

        self.total_energy = total_energy_bcd if valid else None
        self.current_energy = current_energy_bcd if valid else None
        self.real_time_power = real_time_power_bcd if valid else None

        self.total_energy_binary = total_energy_binary if valid else None
        self.current_energy_binary = current_energy_binary if valid else None
        self.real_time_power_binary = real_time_power_binary if valid else None


class Group5Response(Response):
    """Group 5 response with humidity, defrost and more."""

    def __init__(self, payload: memoryview) -> None:
        super().__init__(payload)

        self.humidity = None
        self.defrost = None
        self.outdoor_fan_speed = None

        self._parse(payload)

    def _parse(self, payload: memoryview) -> None:

        self.humidity = payload[4] if payload[4] != 0 else None

        self.outdoor_fan_speed = 8 * payload[8]

        self.defrost = bool(payload[10])


class Group7Response(Response):
    """Group 7 response — outdoor unit power consumption.

    Contains the real-time power draw of the outdoor unit in Watts.
    """

    def __init__(self, payload: memoryview) -> None:
        super().__init__(payload)

        # NOTE: This represents the power consumption of the outdoor unit.
        # For a Midea PortaSplit, this would effectively be the indoor unit.
        self.outdoor_unit_power: Optional[float] = None

        self._parse(payload)

    def _parse(self, payload: memoryview) -> None:
        # Two-byte little-endian power value in Watts
        self.outdoor_unit_power = payload[10] + 256 * payload[11]


class Group11Response(Response):
    """Group 11 response — indoor unit louvers angles

    Contains the actual angles of the horizontal and vertical louvers of the indoor unit, in degrees,
    """

    def __init__(self, payload: memoryview) -> None:
        super().__init__(payload)

        self.horizontal_louvers_angle: Optional[int] = None
        self.vertical_louvers_angle: Optional[int] = None

        self._parse(payload)

    def _parse(self, payload: memoryview) -> None:
        self.horizontal_louvers_angle = payload[9]
        self.vertical_louvers_angle = payload[12]
