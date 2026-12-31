import logging
import unittest
from typing import cast

from msmart.const import DeviceType, FrameType
from msmart.frame import Frame, InvalidFrameException

from .command import *


class _TestResponseBase(unittest.TestCase):
    """Base class that provides some common methods for derived classes."""

    def assertHasAttr(self, obj, attr) -> None:
        """Assert that an object has an attribute."""
        self.assertTrue(hasattr(obj, attr),
                        msg=f"Object {obj} lacks attribute '{attr}'.")

    def _test_build_response(self, msg) -> Response:
        """Build a response from the frame and assert it exists."""
        resp = Response.construct(msg)
        self.assertIsNotNone(resp)
        return resp

    def _test_check_attributes(self, obj, expected_attrs) -> None:
        """Assert that an object has all expected attributes."""
        for attr in expected_attrs:
            self.assertHasAttr(obj, attr)


class TestCommand(unittest.TestCase):

    def test_frame(self) -> None:
        """Test that we frame a command properly."""

        EXPECTED_PAYLOAD = bytes.fromhex(
            "418100ff03ff00020000000000000000000000000311f4")

        # Override message id to match test data
        Command._message_id = 0x10

        # Build frame from command
        command = GetStateCommand()
        frame = command.tobytes()
        self.assertIsNotNone(frame)

        # Assert that frame is valid
        with memoryview(frame) as frame_mv:
            Frame.validate(frame_mv, DeviceType.AIR_CONDITIONER)

        # Check frame payload to ensure it matches expected
        self.assertEqual(frame[10:-1], EXPECTED_PAYLOAD)

        # Check length byte
        self.assertEqual(frame[1], len(
            EXPECTED_PAYLOAD) + Frame._HEADER_LENGTH)

        # Check device type
        self.assertEqual(frame[2], DeviceType.AIR_CONDITIONER)

        # Check frame type
        self.assertEqual(frame[9], FrameType.QUERY)


class TestSetStateCommand(unittest.TestCase):
    """Test building of set state commands, focused on timer encoding."""

    def test_encode_timer(self) -> None:
        """Test relative timer minute-to-byte encoding."""
        # Disabled
        self.assertEqual(SetStateCommand._encode_timer(0), (0x7F, 0))
        self.assertEqual(SetStateCommand._encode_timer(-5), (0x7F, 0))

        # Whole quarter-hour values have no remainder
        self.assertEqual(SetStateCommand._encode_timer(30), (0x82, 0))
        self.assertEqual(SetStateCommand._encode_timer(90), (0x86, 0))

        # Sub-15-minute remainder is returned separately
        self.assertEqual(SetStateCommand._encode_timer(77), (0x85, 2))

        # Values are clamped to 24 hours
        self.assertEqual(SetStateCommand._encode_timer(99999), (0xE0, 0))

    def test_decode_timer(self) -> None:
        """Test relative timer byte-to-minute decoding."""
        # Disabled (enable bit not set)
        self.assertEqual(StateResponse._decode_timer(0x7F, 0), 0)
        # Enabled but no time set
        self.assertEqual(StateResponse._decode_timer(0xFF, 0), 0)

        # Inverse of encode (remainder is supplied as the stored 15-x nibble)
        self.assertEqual(StateResponse._decode_timer(0x82, 15), 30)
        self.assertEqual(StateResponse._decode_timer(0x86, 15), 90)
        self.assertEqual(StateResponse._decode_timer(0x85, 13), 77)

    def test_timer_matches_app(self) -> None:
        """Test every timer value against the formulas used by the Midea app."""
        for minutes in range(1, 24 * 60 + 1):
            command = SetStateCommand()
            command.on_timer = minutes
            command.off_timer = 24 * 60 + 1 - minutes
            body = command.tobytes()[10:-1]

            for value, timer_byte, nibble in (
                    (command.on_timer, body[4], body[6] >> 4),
                    (command.off_timer, body[5], body[6] & 0xF)):
                with self.subTest(minutes=value):
                    # App encode: composeStandardSet
                    self.assertEqual(timer_byte, 0x80 | value // 15)
                    self.assertEqual(nibble, 15 - value % 15)
                    # App decode: praser0xC0
                    self.assertEqual(
                        ((timer_byte & 0x7F) + 1) * 15 - nibble, value)
                    self.assertEqual(
                        StateResponse._decode_timer(timer_byte, nibble), value)

    def test_tobytes_timer_valid(self) -> None:
        """Test that the timer valid flag shares a byte with the fan speed."""
        command = SetStateCommand()
        command.fan_speed = 102
        self.assertEqual(command.tobytes()[10:-1][3], 102)

        command.timer_valid = True
        self.assertEqual(command.tobytes()[10:-1][3], 0x80 | 102)

    def test_tobytes_timers(self) -> None:
        """Test that timers are encoded into the correct command body bytes."""
        # Active timers: power-on 90 min, power-off 30 min
        command = SetStateCommand()
        command.on_timer = 90
        command.off_timer = 30
        body = command.tobytes()[10:-1]
        self.assertEqual(body[4], 0x86)
        self.assertEqual(body[5], 0x82)
        self.assertEqual(body[6], 0xFF)

        # Default (disabled) timers
        command = SetStateCommand()
        body = command.tobytes()[10:-1]
        self.assertEqual(body[4], 0x7F)
        self.assertEqual(body[5], 0x7F)


class TestStateResponse(_TestResponseBase):
    """Test device state response messages."""

    # Attributes expected in state response objects
    EXPECTED_ATTRS = [
        "power_on",
        "target_temperature",
        "operational_mode",
        "fan_speed",
        "swing_mode",
        "turbo",
        "eco",
        "sleep",
        "fahrenheit",
        "indoor_temperature",
        "outdoor_temperature",
        "filter_alert",
        "display_on",
        "freeze_protection",
        "follow_me",
        "purifier",
        "target_humidity",
        "aux_heat",
        "independent_aux_heat",
        "error_code",
        "on_timer",
        "off_timer",
    ]

    def _test_response(self, msg) -> StateResponse:
        resp = self._test_build_response(msg)
        self._test_check_attributes(resp, self.EXPECTED_ATTRS)
        return cast(StateResponse, resp)

    def _build_with_timers(self, base: bytearray, on_byte: int, off_byte: int, minutes_byte: int) -> StateResponse:
        """Build a StateResponse from a base payload with overridden timer bytes."""
        payload = bytearray(base)
        payload[4] = on_byte
        payload[5] = off_byte
        payload[6] = minutes_byte
        with memoryview(bytes(payload)) as mv_payload:
            return cast(StateResponse, StateResponse(mv_payload))

    def test_timers(self) -> None:
        """Test decoding of relative countdown timers."""
        # Raw state response payload with disabled timers (bytes 4-6 = 7f 7f 00)
        BASE = bytearray.fromhex(
            "c00181667f7f003c0000006156050036000000000000004a")

        # Disabled timers
        resp = self._build_with_timers(BASE, 0x7F, 0x7F, 0x00)
        self.assertEqual(resp.on_timer, 0)
        self.assertEqual(resp.off_timer, 0)

        # Power-on timer 90 min, power-off timer 30 min (no sub-15-minute remainder)
        resp = self._build_with_timers(BASE, 0x86, 0x82, 0xFF)
        self.assertEqual(resp.on_timer, 90)
        self.assertEqual(resp.off_timer, 30)

        # Power-on timer 77 min (2 minute remainder), power-off disabled
        resp = self._build_with_timers(BASE, 0x85, 0x7F, 0xD0)
        self.assertEqual(resp.on_timer, 77)
        self.assertEqual(resp.off_timer, 0)

    def test_message_checksum(self) -> None:
        # https://github.com/mill1000/midea-ac-py/issues/11#issuecomment-1650647625
        # V3 state response with checksum as CRC, and shorter than expected
        TEST_MESSAGE_CHECKSUM_AS_CRC = bytes.fromhex(
            "aa1eac00000000000003c0004b1e7f7f000000000069630000000000000d33")
        resp = self._test_response(TEST_MESSAGE_CHECKSUM_AS_CRC)

        # Assert response is a state response
        self.assertEqual(type(resp), StateResponse)

        # Suppress type errors
        resp = cast(StateResponse, resp)

        self.assertEqual(resp.target_temperature, 27.0)
        self.assertEqual(resp.indoor_temperature, 27.5)
        self.assertEqual(resp.outdoor_temperature, 24.5)

    def test_message_v2(self) -> None:
        # V2 state response
        TEST_MESSAGE_V2 = bytes.fromhex(
            "aa22ac00000000000303c0014566000000300010045eff00000000000000000069fdb9")
        resp = self._test_response(TEST_MESSAGE_V2)

        # Assert response is a state response
        self.assertEqual(type(resp), StateResponse)

        # Suppress type errors
        resp = cast(StateResponse, resp)

        self.assertEqual(resp.target_temperature, 21.0)
        self.assertEqual(resp.indoor_temperature, 22.0)
        self.assertEqual(resp.outdoor_temperature, None)

    def test_message_v3(self) -> None:
        # V3 state response
        TEST_MESSAGE_V3 = bytes.fromhex(
            "aa23ac00000000000303c00145660000003c0010045c6b20000000000000000000020d79")
        resp = self._test_response(TEST_MESSAGE_V3)

        # Assert response is a state response
        self.assertEqual(type(resp), StateResponse)

        # Suppress type errors
        resp = cast(StateResponse, resp)

        self.assertEqual(resp.target_temperature, 21.0)
        self.assertEqual(resp.indoor_temperature, 21.0)
        self.assertEqual(resp.outdoor_temperature, 28.5)

    def test_message_additional_precision(self) -> None:
        """Test decoding of temperatures with higher precision."""
        # Messages with additional temperature precision bits
        TEST_MESSAGES = {
            # https://github.com/mill1000/midea-msmart/issues/89#issuecomment-1783316836
            (24.0, 24.6, 9.5): bytes.fromhex(
                "aa23ac00000000000203c00188647f7f000000000063450c0056190000000000000497c3"),
            # https://github.com/mill1000/midea-msmart/issues/89#issuecomment-1782352164
            (24.0, 26.5, 9.7): bytes.fromhex(
                "aa23ac00000000000203c00188647f7f000000000067450c00750000000000000001a3b0"),
            (24.0, 25.0, 9.5): bytes.fromhex(
                "aa23ac00000000000203c00188647f7f000080000064450c00501d00000000000001508e"),
        }

        for targets, message in TEST_MESSAGES.items():
            # Create response from the message
            resp = self._test_response(message)

            # Assert response is a state response
            self.assertEqual(type(resp), StateResponse)

            # Suppress type errors
            resp = cast(StateResponse, resp)

            target, indoor, outdoor = targets

            self.assertEqual(resp.target_temperature, target)
            self.assertEqual(resp.indoor_temperature, indoor)
            self.assertEqual(resp.outdoor_temperature, outdoor)

        # Raw responses with additional temperature precision bits
        TEST_RESPONSES = {
            # https://github.com/mill1000/midea-ac-py/issues/39#issuecomment-1729884851
            # Corrected target values from user reported values
            (16.0, 23.2, 18.4): bytes.fromhex("c00181667f7f003c00000060560400420000000000000048"),
            (16.5, 23.4, 18.4): bytes.fromhex("c00191667f7f003c00000060560400440000000000000049"),
            (17.0, 23.6, 18.3): bytes.fromhex("c00181667f7f003c0000006156050036000000000000004a"),
            (17.5, 23.8, 18.2): bytes.fromhex("c00191667f7f003c0000006156050028000000000000004b"),
            (18.0, 23.8, 18.2): bytes.fromhex("c00182667f7f003c0000006156060028000000000000004c"),
            (18.5, 23.8, 18.2): bytes.fromhex("c00192667f7f003c0000006156060028000000000000004d"),
            (19.0, 23.8, 18.2): bytes.fromhex("c00183667f7f003c0000006156070028000000000000004e"),
            (19.5, 23.5, 18.5): bytes.fromhex("c00193667f7f003c00000061570700550000000000000050"),
        }

        for targets, payload in TEST_RESPONSES.items():
            # Create response
            with memoryview(payload) as mv_payload:
                resp = StateResponse(mv_payload)

            # Assert that it exists
            self.assertIsNotNone(resp)

            # Assert response is a state response
            self.assertEqual(type(resp), StateResponse)

            # Suppress type errors
            resp = cast(StateResponse, resp)

            target, indoor, outdoor = targets

            self.assertEqual(resp.target_temperature, target)
            self.assertEqual(resp.indoor_temperature, indoor)
            self.assertEqual(resp.outdoor_temperature, outdoor)

    def test_target_temperature(self) -> None:
        """Test decoding of target temperature from a variety of state responses."""
        TEST_PAYLOADS = {
            # https://github.com/mill1000/midea-ac-py/issues/39#issuecomment-1729884851
            # Corrected target values from user reported values
            16.0: bytes.fromhex("c00181667f7f003c00000060560400420000000000000048"),
            16.5: bytes.fromhex("c00191667f7f003c00000060560400440000000000000049"),
            17.0: bytes.fromhex("c00181667f7f003c0000006156050036000000000000004a"),
            17.5: bytes.fromhex("c00191667f7f003c0000006156050028000000000000004b"),
            18.0: bytes.fromhex("c00182667f7f003c0000006156060028000000000000004c"),
            18.5: bytes.fromhex("c00192667f7f003c0000006156060028000000000000004d"),
            19.0: bytes.fromhex("c00183667f7f003c0000006156070028000000000000004e"),
            19.5: bytes.fromhex("c00193667f7f003c00000061570700550000000000000050"),

            # Midea U-Shaped
            16.0: bytes.fromhex("c00040660000003c00000062680400000000000000000004"),
            16.5: bytes.fromhex("c00050660000003c00000062670400000000000000000004"),
        }

        for target, payload in TEST_PAYLOADS.items():
            # Create response
            with memoryview(payload) as mv_payload:
                resp = StateResponse(mv_payload)

            # Assert that it exists
            self.assertIsNotNone(resp)

            # Assert response is a state response
            self.assertEqual(type(resp), StateResponse)

            # Suppress type errors
            resp = cast(StateResponse, resp)

            # Assert that expected target temperature matches
            self.assertEqual(resp.target_temperature, target)


class TestCapabilitiesResponse(_TestResponseBase):
    """Test device capabilities response messages."""

    # Properties expected in capabilities responses
    EXPECTED_ATTRS = [
        "anion",
        "fan_silent", "fan_low", "fan_medium", "fan_high", "fan_auto", "fan_custom",
        "breeze_away", "breeze_away_direction", "breeze_control",
        "breezeless", "cascade", "fresh_air",
        "swing_horizontal_angle", "swing_vertical_angle",
        "swing_horizontal", "swing_vertical", "swing_both",
        "dry_mode", "cool_mode", "heat_mode", "auto_mode",
        "aux_heat_mode", "aux_mode", "aux_electric_heat",
        "eco", "ieco_cool", "ieco_heat", "turbo_cool", "turbo_heat", "freeze_protection",
        "display_control", "filter_reminder",
        "min_temperature", "max_temperature",
        "energy_stats", "humidity", "target_humidity", "self_clean",
        "rate_select_levels", "out_silent"
    ]

    def test_properties(self) -> None:
        """Test that the capabilities response has the expected properties."""

        # Construct a response from a dummy payload with no caps
        with memoryview(b"\xb5\x00") as data:
            resp = CapabilitiesResponse(data)
        self.assertIsNotNone(resp)

        # Check that the object has all the expected properties
        self._test_check_attributes(resp, self.EXPECTED_ATTRS)

    def test_capabilities_parsers(self) -> None:
        """Test the generic capabilities parsers. e.g. bool, get_value"""

        def _build_capability_response(cap, value) -> CapabilitiesResponse:
            data = b"\xBA\x01" + \
                cap.to_bytes(2, "little") + b"\x01" + bytes([value])
            with memoryview(data) as mv_data:
                resp = CapabilitiesResponse(mv_data)
            self.assertIsNotNone(resp)
            return resp

        # Test BREEZELESS capability which uses a get_value parser. e.g. X == 1
        self.assertEqual(_build_capability_response(
            CapabilityId.BREEZELESS, 0)._capabilities["breezeless"], False)
        self.assertEqual(_build_capability_response(
            CapabilityId.BREEZELESS, 1)._capabilities["breezeless"], True)
        self.assertEqual(_build_capability_response(
            CapabilityId.BREEZELESS, 100)._capabilities["breezeless"], False)

        # Test FRESH_AIR capability which uses a get_value parser. e.g. X == 1
        self.assertEqual(_build_capability_response(
            CapabilityId.FRESH_AIR, 0)._capabilities["fresh_air"], False)
        self.assertEqual(_build_capability_response(
            CapabilityId.FRESH_AIR, 1)._capabilities["fresh_air"], True)
        self.assertEqual(_build_capability_response(
            CapabilityId.FRESH_AIR, 100)._capabilities["fresh_air"], False)

        # Test PRESET_ECO capability which uses an array parser
        resp = _build_capability_response(CapabilityId.PRESET_ECO, 0)
        self.assertEqual(resp._capabilities["eco"], False)

        resp = _build_capability_response(CapabilityId.PRESET_ECO, 1)
        self.assertEqual(resp._capabilities["eco"], True)

        resp = _build_capability_response(CapabilityId.PRESET_ECO, 2)
        self.assertEqual(resp._capabilities["eco"], True)

        # Test PRESET_TURBO capability which uses 2 custom parsers.
        # e.g. turbo_heat -> X == 1 or X == 3, turbo_cool -> X < 2
        resp = _build_capability_response(CapabilityId.PRESET_TURBO, 0)
        self.assertEqual(resp._capabilities["turbo_heat"], False)
        self.assertEqual(resp._capabilities["turbo_cool"], True)

        resp = _build_capability_response(CapabilityId.PRESET_TURBO, 1)
        self.assertEqual(resp._capabilities["turbo_heat"], True)
        self.assertEqual(resp._capabilities["turbo_cool"], True)

        resp = _build_capability_response(CapabilityId.PRESET_TURBO, 3)
        self.assertEqual(resp._capabilities["turbo_heat"], True)
        self.assertEqual(resp._capabilities["turbo_cool"], False)

        resp = _build_capability_response(CapabilityId.PRESET_TURBO, 4)
        self.assertEqual(resp._capabilities["turbo_heat"], False)
        self.assertEqual(resp._capabilities["turbo_cool"], False)

        # Test BREEZE_AWAY_DIRECTION capability
        self.assertEqual(_build_capability_response(
            CapabilityId.BREEZE_AWAY_DIRECTION, 0)._capabilities["breeze_away_direction"], False)
        self.assertEqual(_build_capability_response(
            CapabilityId.BREEZE_AWAY_DIRECTION, 1)._capabilities["breeze_away_direction"], True)
        self.assertEqual(_build_capability_response(
            CapabilityId.BREEZE_AWAY_DIRECTION, 2)._capabilities["breeze_away_direction"], True)
        self.assertEqual(_build_capability_response(
            CapabilityId.BREEZE_AWAY_DIRECTION, 3)._capabilities["breeze_away_direction"], True)

    def test_capabilities(self) -> None:
        """Test that we decode capabilities responses as expected."""
        # https://github.com/mill1000/midea-ac-py/issues/13#issuecomment-1657485359
        # Identical payload received in https://github.com/mill1000/midea-msmart/issues/88#issuecomment-1781972832

        TEST_CAPABILITIES_RESPONSE = bytes.fromhex(
            "aa29ac00000000000303b5071202010113020101140201011502010116020101170201001a020101dedb")
        resp = self._test_build_response(TEST_CAPABILITIES_RESPONSE)
        resp = cast(CapabilitiesResponse, resp)

        EXPECTED_RAW_CAPABILITIES = {
            "eco": True,
            "freeze_protection": True, "heat_mode": True,
            "cool_mode": True, "dry_mode": True,
            "aux_heat_mode": False, "aux_mode": False,
            "auto_mode": True,
            "swing_horizontal": True, "swing_vertical": True,
            "energy_stats": False, "energy_setting": False, "energy_bcd": False,
            "filter_notice": False, "filter_clean": False,
            "turbo_heat": True, "turbo_cool": True
        }
        # Ensure raw decoded capabilities match
        self.assertEqual(resp._capabilities, EXPECTED_RAW_CAPABILITIES)

        EXPECTED_CAPABILITIES = {
            "anion": False, "fan_silent": False,
            "fan_low": True, "fan_medium": True,
            "fan_high": True, "fan_auto": True,
            "fan_custom": False, "breeze_away": False, "breeze_away_direction": False,
            "breeze_control": False, "breezeless": False, "cascade": False, "fresh_air": False,
            "swing_horizontal_angle": False, "swing_vertical_angle": False,
            "swing_horizontal": True, "swing_vertical": True,
            "swing_both": True,
            "dry_mode": True, "cool_mode": True,
            "heat_mode": True, "auto_mode": True,
            "aux_heat_mode": False, "aux_mode": False,
            "aux_electric_heat": False,
            "eco": True, "ieco_cool": False, "ieco_heat": False,
            "turbo_cool": True, "turbo_heat": True, "freeze_protection": True,
            "display_control": False, "filter_reminder": False,
            "min_temperature": 16.0, "max_temperature": 30.0,
            "energy_stats": False, "humidity": False,
            "target_humidity": False, "self_clean": False,
            "rate_select_levels": None, "out_silent": False
        }
        # Check capabilities properties match
        for prop in self.EXPECTED_ATTRS:
            self.assertEqual(getattr(resp, prop),
                             EXPECTED_CAPABILITIES[prop], prop)

        # Check if there are additional capabilities
        self.assertEqual(resp.additional_capabilities, False)

    def test_capabilities_2(self) -> None:
        """Test that we decode capabilities responses as expected."""
        # https://github.com/mac-zhou/midea-ac-py/pull/177#issuecomment-1259772244
        TEST_CAPABILITIES_RESPONSE = bytes.fromhex(
            "aa3dac00000000000203b50a12020101180001001402010115020101160201001a020101100201011f020100250207203c203c203c00400001000100c83a")

        # Test case includes an unknown capability 0x40 that generates a warning
        with self.assertLogs("msmart", logging.DEBUG) as log:
            resp = self._test_build_response(TEST_CAPABILITIES_RESPONSE)
            resp = cast(CapabilitiesResponse, resp)

            # Check debug message is generated for ID 0x0040
            self.assertRegex("\n".join(log.output),
                             "Ignored unknown capability <CapabilityId._UNKNOWN: 64>.")

        EXPECTED_RAW_CAPABILITIES = {
            "eco": True, "breezeless": False,
            "heat_mode": True, "cool_mode": True, "dry_mode": True,
            "aux_heat_mode": False, "aux_mode": False,
            "auto_mode": True, "swing_horizontal": True, "swing_vertical": True,
            "energy_stats": False, "energy_setting": False, "energy_bcd": False,
            "turbo_heat": True, "turbo_cool": True,
            "fan_custom": True, "fan_silent": False, "fan_low": False,
            "fan_medium": False,  "fan_high": False, "fan_auto": False,
            "humidity_auto_set": False, "humidity_manual_set": False,
            "cool_min_temperature": 16.0, "cool_max_temperature": 30.0,
            "auto_min_temperature": 16.0, "auto_max_temperature": 30.0,
            "heat_min_temperature": 16.0, "heat_max_temperature": 30.0,
            "decimals": False
        }
        # Ensure raw decoded capabilities match
        self.assertEqual(resp._capabilities, EXPECTED_RAW_CAPABILITIES)

        EXPECTED_CAPABILITIES = {
            "anion": False, "fan_silent": True,
            "fan_low": True, "fan_medium": True,
            "fan_high": True, "fan_auto": True,
            "fan_custom": True, "breeze_away": False, "breeze_away_direction": False,
            "breeze_control": False, "breezeless": False, "cascade": False, "fresh_air": False,
            "swing_horizontal_angle": False, "swing_vertical_angle": False,
            "swing_horizontal": True, "swing_vertical": True,
            "swing_both": True,
            "dry_mode": True, "cool_mode": True,
            "heat_mode": True, "auto_mode": True,
            "aux_heat_mode": False, "aux_mode": False,
            "aux_electric_heat": False,
            "eco": True, "ieco_cool": False, "ieco_heat": False,
            "turbo_cool": True, "turbo_heat": True, "freeze_protection": False,
            "display_control": False, "filter_reminder": False,
            "min_temperature": 16.0, "max_temperature": 30.0,
            "energy_stats": False, "humidity": False,
            "target_humidity": False, "self_clean": False,
            "rate_select_levels": None, "out_silent": False
        }
        # Check capabilities properties match
        for prop in self.EXPECTED_ATTRS:
            self.assertEqual(getattr(resp, prop),
                             EXPECTED_CAPABILITIES[prop], prop)

        # Check if there are additional capabilities
        self.assertEqual(resp.additional_capabilities, True)

    def test_capabilities_3(self) -> None:
        """Test that we decode capabilities responses as expected."""
        # Toshiba Smart Window Unit (2019)
        TEST_CAPABILITIES_RESPONSE = bytes.fromhex(
            "aa29ac00000000000303b507120201021402010015020102170201021a0201021002010524020101990d")
        resp = self._test_build_response(TEST_CAPABILITIES_RESPONSE)
        resp = cast(CapabilitiesResponse, resp)

        EXPECTED_RAW_CAPABILITIES = {
            "eco": True, "heat_mode": False,
            "cool_mode": True, "dry_mode": True, "auto_mode": True,
            "aux_heat_mode": False, "aux_mode": False,
            "swing_horizontal": False, "swing_vertical": False,
            "filter_notice": True, "filter_clean": False, "turbo_heat": False,
            "turbo_cool": False,
            "fan_custom": False, "fan_silent": False, "fan_low": True,
            "fan_medium": True,  "fan_high": True, "fan_auto": True,
            "display_control": True
        }
        # Ensure raw decoded capabilities match
        self.assertEqual(resp._capabilities, EXPECTED_RAW_CAPABILITIES)

        EXPECTED_CAPABILITIES = {
            "anion": False, "fan_silent": False,
            "fan_low": True, "fan_medium": True,
            "fan_high": True, "fan_auto": True,
            "fan_custom": False, "breeze_away": False, "breeze_away_direction": False,
            "breeze_control": False, "breezeless": False, "cascade": False, "fresh_air": False,
            "swing_horizontal_angle": False, "swing_vertical_angle": False,
            "swing_horizontal": False, "swing_vertical": False,
            "swing_both": False,
            "dry_mode": True, "cool_mode": True,
            "heat_mode": False, "auto_mode": True,
            "aux_heat_mode": False, "aux_mode": False,
            "aux_electric_heat": False,
            "eco": True, "ieco_cool": False, "ieco_heat": False,
            "turbo_cool": False, "turbo_heat": False, "freeze_protection": False,
            "display_control": True, "filter_reminder": True,
            "min_temperature": 16.0, "max_temperature": 30.0,
            "energy_stats": False, "humidity": False,
            "target_humidity": False, "self_clean": False,
            "rate_select_levels": None, "out_silent": False
        }
        # Check capabilities properties match
        for prop in self.EXPECTED_ATTRS:
            self.assertEqual(getattr(resp, prop),
                             EXPECTED_CAPABILITIES[prop], prop)

        # Check if there are additional capabilities
        self.assertEqual(resp.additional_capabilities, False)

    def test_capabilities_4(self) -> None:
        """Test that we decode capabilities responses as expected."""
        # Midea U-shaped Window Unit (2022)
        TEST_CAPABILITIES_RESPONSE = bytes.fromhex(
            "aa39ac00000000000303b50912020102130201001402010015020100170201021a02010010020101250207203c203c203c00240201010102a1a0")
        resp = self._test_build_response(TEST_CAPABILITIES_RESPONSE)
        resp = cast(CapabilitiesResponse, resp)

        EXPECTED_RAW_CAPABILITIES = {
            "eco": True, "freeze_protection": False,
            "heat_mode": False, "cool_mode": True, "dry_mode": True, "auto_mode": True,
            "aux_heat_mode": False, "aux_mode": False,
            "swing_horizontal": False, "swing_vertical": True, "filter_notice": True,
            "filter_clean": False, "turbo_heat": False, "turbo_cool": True,
            "fan_custom": True, "fan_silent": False, "fan_low": False,
            "fan_medium": False,  "fan_high": False, "fan_auto": False,
            "cool_min_temperature": 16.0, "cool_max_temperature": 30.0,
            "auto_min_temperature": 16.0, "auto_max_temperature": 30.0,
            "heat_min_temperature": 16.0, "heat_max_temperature": 30.0,
            "decimals": False, "display_control": True
        }
        # Ensure raw decoded capabilities match
        self.assertEqual(resp._capabilities, EXPECTED_RAW_CAPABILITIES)

        EXPECTED_CAPABILITIES = {
            "anion": False, "fan_silent": True,
            "fan_low": True, "fan_medium": True,
            "fan_high": True, "fan_auto": True,
            "fan_custom": True, "breeze_away": False, "breeze_away_direction": False,
            "breeze_control": False, "breezeless": False, "cascade": False, "fresh_air": False,
            "swing_horizontal_angle": False, "swing_vertical_angle": False,
            "swing_horizontal": False, "swing_vertical": True,
            "swing_both": False,
            "dry_mode": True, "cool_mode": True,
            "heat_mode": False, "auto_mode": True,
            "aux_heat_mode": False, "aux_mode": False,
            "aux_electric_heat": False,
            "eco": True, "ieco_cool": False, "ieco_heat": False,
            "turbo_cool": True, "turbo_heat": False, "freeze_protection": False,
            "display_control": True, "filter_reminder": True,
            "min_temperature": 16.0, "max_temperature": 30.0,
            "energy_stats": False, "humidity": False,
            "target_humidity": False, "self_clean": False,
            "rate_select_levels": None, "out_silent": False
        }
        # Check capabilities properties match
        for prop in self.EXPECTED_ATTRS:
            self.assertEqual(getattr(resp, prop),
                             EXPECTED_CAPABILITIES[prop], prop)

        # Check if there are additional capabilities
        self.assertEqual(resp.additional_capabilities, True)

    def test_additional_capabilities(self) -> None:
        self.maxDiff = None
        """Test that we decode capabilities and additional capabilities responses as expected."""
        # https://github.com/mill1000/midea-ac-py/issues/60#issuecomment-1867498321
        TEST_CAPABILITIES_RESPONSE = bytes.fromhex(
            "aa3dac00000000000303b50a12020101430001011402010115020101160201001a020101100201011f020103250207203c203c203c05400001000100c805")

        # Test case includes an unknown capability 0x40 that generates a log
        with self.assertLogs("msmart", logging.DEBUG) as log:
            resp = self._test_build_response(TEST_CAPABILITIES_RESPONSE)
            resp = cast(CapabilitiesResponse, resp)

            # Check debug message is generated for ID 0x0040
            self.assertRegex("\n".join(log.output),
                             "Ignored unknown capability <CapabilityId._UNKNOWN: 64>.")

        EXPECTED_RAW_CAPABILITIES = {
            "eco": True,
            "breeze_control": True,
            "heat_mode": True, "cool_mode": True, "dry_mode": True, "auto_mode": True,
            "aux_heat_mode": False, "aux_mode": False,
            "swing_horizontal": True, "swing_vertical": True,
            "energy_stats": False, "energy_setting": False, "energy_bcd": False,
            "turbo_heat": True, "turbo_cool": True,
            "fan_silent": False, "fan_low": False, "fan_medium": False, "fan_high": False, "fan_auto": False, "fan_custom": True,
            "humidity_auto_set": False, "humidity_manual_set": True,
            "cool_min_temperature": 16.0, "cool_max_temperature": 30.0,
            "auto_min_temperature": 16.0, "auto_max_temperature": 30.0,
            "heat_min_temperature": 16.0, "heat_max_temperature": 30.0,
            "decimals": True
        }
        # Ensure raw decoded capabilities match
        self.assertEqual(resp._capabilities, EXPECTED_RAW_CAPABILITIES)

        # Check if there are additional capabilities
        self.assertEqual(resp.additional_capabilities, True)

        # Additional capabilities response
        TEST_ADDITIONAL_CAPABILITIES_RESPONSE = bytes.fromhex(
            "aa23ac00000000000303b5051e020101130201012202010019020100390001010000febe")
        additional_resp = self._test_build_response(
            TEST_ADDITIONAL_CAPABILITIES_RESPONSE)
        additional_resp = cast(CapabilitiesResponse, additional_resp)

        EXPECTED_ADDITIONAL_RAW_CAPABILITIES = {
            "freeze_protection": True,
            "fahrenheit": True,
            "aux_electric_heat": False,
            "self_clean": True,
            "anion": True
        }
        # Ensure raw decoded capabilities match
        self.assertEqual(additional_resp._capabilities,
                         EXPECTED_ADDITIONAL_RAW_CAPABILITIES)

        # Ensure the additional capabilities response doesn't also want more capabilities
        self.assertEqual(additional_resp.additional_capabilities, False)

        # Check that merging the capabilities produced expected results
        resp.merge(additional_resp)

        EXPECTED_MERGED_RAW_CAPABILITIES = {
            "eco": True,
            "breeze_control": True,
            "heat_mode": True, "cool_mode": True, "dry_mode": True, "auto_mode": True,
            "aux_heat_mode": False, "aux_mode": False,
            "swing_horizontal": True, "swing_vertical": True,
            "energy_stats": False, "energy_setting": False, "energy_bcd": False,
            "turbo_heat": True, "turbo_cool": True,
            "fan_silent": False, "fan_low": False, "fan_medium": False, "fan_high": False, "fan_auto": False, "fan_custom": True,
            "humidity_auto_set": False, "humidity_manual_set": True,
            "cool_min_temperature": 16.0, "cool_max_temperature": 30.0,
            "auto_min_temperature": 16.0, "auto_max_temperature": 30.0,
            "heat_min_temperature": 16.0, "heat_max_temperature": 30.0,
            "decimals": True,
            "freeze_protection": True,
            "fahrenheit": True,
            "aux_electric_heat": False,
            "self_clean": True,
            "anion": True
        }
        # Ensure raw decoded capabilities match
        self.assertEqual(resp._capabilities, EXPECTED_MERGED_RAW_CAPABILITIES)

        EXPECTED_CAPABILITIES = {
            "anion": True, "fan_silent": True,
            "fan_low": True, "fan_medium": True,
            "fan_high": True, "fan_auto": True,
            "fan_custom": True, "breeze_away": False, "breeze_away_direction": False,
            "breeze_control": True, "breezeless": False, "cascade": False, "fresh_air": False,
            "swing_horizontal_angle": False, "swing_vertical_angle": False,
            "swing_horizontal": True, "swing_vertical": True,
            "swing_both": True,
            "dry_mode": True, "cool_mode": True,
            "heat_mode": True, "auto_mode": True,
            "aux_heat_mode": False, "aux_mode": False,
            "aux_electric_heat": False,
            "eco": True, "ieco_cool": False, "ieco_heat": False,
            "turbo_cool": True, "turbo_heat": True, "freeze_protection": True,
            "display_control": False, "filter_reminder": False,
            "min_temperature": 16.0, "max_temperature": 30.0,
            "energy_stats": False, "humidity": True,
            "target_humidity": True, "self_clean": True,
            "rate_select_levels": None, "out_silent": False
        }
        # Check capabilities properties match
        for prop in self.EXPECTED_ATTRS:
            self.assertEqual(getattr(resp, prop),
                             EXPECTED_CAPABILITIES[prop], prop)

    def test_capabilities_aux_heat(self) -> None:
        """Test that we decode capabilities that include aux heating support."""
        self.maxDiff = None

        # https://github.com/mill1000/midea-ac-py/issues/297#issuecomment-2622720960
        TEST_CAPABILITIES_RESPONSE = bytes.fromhex(
            "aa29ac00000000000303b50514020109150201021a020101250207203c203c203c003402010101007b1d")

        # Test case includes an unknown capability 0x40 that generates a log
        with self.assertLogs("msmart", logging.DEBUG) as log:
            resp = self._test_build_response(TEST_CAPABILITIES_RESPONSE)
            resp = cast(CapabilitiesResponse, resp)

            # Check debug message is generated for some unsupported capabilities
            self.assertRegex("\n".join(log.output),
                             "Unsupported capability <CapabilityId.BODY_CHECK: 564>.")

        self.assertIn("aux_mode", resp._capabilities)
        self.assertIn("aux_heat_mode", resp._capabilities)

        # Additional capabilities response
        TEST_ADDITIONAL_CAPABILITIES_RESPONSE = bytes.fromhex(
            "aa2fac00000000000303b508100201051f020100300001001302010019020101390001009300010194000101000095ca")

        additional_resp = self._test_build_response(
            TEST_ADDITIONAL_CAPABILITIES_RESPONSE)
        additional_resp = cast(CapabilitiesResponse, additional_resp)

        self.assertIn("aux_electric_heat", additional_resp._capabilities)

        # Merge capabilities and check final properties
        resp.merge(additional_resp)

        self.assertEqual(resp.aux_mode, True)
        self.assertEqual(resp.aux_heat_mode, True)
        self.assertEqual(resp.aux_electric_heat, True)

    def test_capabilities_flash(self) -> None:
        """Test that we decode capabilities that include flash support."""
        self.maxDiff = None

        TEST_RESPONSES = [
            # https://github.com/mill1000/midea-ac-py/issues/343#issuecomment-2864149742
            bytes.fromhex(
                "aa27ac00000000000303b5051f0201002c020101670001011602010451000101e30001010004f564"),
            # https://github.com/mill1000/midea-ac-py/issues/425#issuecomment-4744546069
            bytes.fromhex("aa56ac00000000000803b51012020100180001001402010115020101160201041a020101100201011f020103250207203c203c203c0551000101e30002080867000102c200010098000101950001019d00010101008b43"),
            #   https://github.com/mill1000/midea-ac-py/issues/426#issue-4693037160
            bytes.fromhex("aa52ac00000000000803b50f120201001402010015020101160201041a02010110020101250207203c203c203c002402010151000101e3000208086700010495000101980001017c000100cd0001000100bd47"),
        ]

        # Test cases include some unsupported capabilities
        with self.assertLogs("msmart", logging.DEBUG) as log:
            for response in TEST_RESPONSES:
                resp = self._test_build_response(response)
                resp = cast(CapabilitiesResponse, resp)

            self.assertIn("flash", resp._capabilities)
            self.assertEqual(resp.flash, True)

    def test_capabilities_cascade(self) -> None:
        """Test that we decode capabilities that include cascade support."""
        self.maxDiff = None

        # https://github.com/mill1000/midea-ac-py/issues/359#issuecomment-3028509967
        TEST_CAPABILITIES_RESPONSE = bytes.fromhex(
            "aa3bac00000000000303b50a1e02010113020101220201001902010039000101580001024200010159000101090001010a000101000000000000cfbf")

        resp = self._test_build_response(TEST_CAPABILITIES_RESPONSE)
        resp = cast(CapabilitiesResponse, resp)

        self.assertIn("cascade", resp._capabilities)
        self.assertEqual(resp.cascade, True)

    def test_capabilities_breeze_away_direction(self) -> None:
        """Test that we decode capabilities that include breeze away direction support."""
        self.maxDiff = None

        # https://github.com/mill1000/midea-ac-py/issues/359#issuecomment-3028509967
        # Payload advertises BREEZE_AWAY_DIRECTION and CASCADE
        TEST_CAPABILITIES_RESPONSE = bytes.fromhex(
            "aa3bac00000000000303b50a1e02010113020101220201001902010039000101580001024200010159000101090001010a000101000000000000cfbf")

        resp = self._test_build_response(TEST_CAPABILITIES_RESPONSE)
        resp = cast(CapabilitiesResponse, resp)

        self.assertIn("breeze_away_direction", resp._capabilities)
        self.assertEqual(resp.breeze_away_direction, True)

    def test_capabilities_out_silent(self) -> None:
        """Test that we decode the OUT_SILENT capability correctly from a real PortaSplit payload."""
        # Real payload from a PortaSplit device containing ID 0x00CD with value 0x03
        TEST_CAPABILITIES_RESPONSE = bytes.fromhex(
            "aa2fac00000000000803b5081f0201002c020101160201043900010151000101e300010113020101cd0001030002365b"
        )

        resp = self._test_build_response(TEST_CAPABILITIES_RESPONSE)
        resp = cast(CapabilitiesResponse, resp)

        self.assertIn("out_silent", resp._capabilities)
        self.assertEqual(resp.out_silent, True)

    def test_capabilities_ieco(self) -> None:
        """Test that we decode the basic IECO capability correctly."""
        # https://github.com/mill1000/midea-msmart/issues/148#issuecomment-2271734098
        TEST_CAPABILITIES_RESPONSE = bytes.fromhex(
            "aa2bac00000000000803b5071f0201002c020101160201043900010151000101e3000101130201010002fa6d"
        )

        resp = self._test_build_response(TEST_CAPABILITIES_RESPONSE)
        resp = cast(CapabilitiesResponse, resp)

        self.assertIn("ieco", resp._capabilities)
        self.assertNotIn("ieco_end", resp._capabilities)

        self.assertEqual(resp.ieco_cool, True)
        self.assertEqual(resp.ieco_heat, False)
        self.assertEqual(resp.ieco_number, 1)

    def test_capabilities_ieco_ecomaster(self) -> None:
        """Test that we decode the IECO capability with ECOMaster support correctly."""
        # https://github.com/mill1000/midea-ac-py/issues/426#issue-4693037160
        TEST_CAPABILITIES_RESPONSE = bytes.fromhex(
            "aa52ac00000000000803b50f120201001402010015020101160201041a02010110020101250207203c203c203c002402010151000101e3000208086700010495000101980001017c000100cd0001000100bd47"
        )

        resp = self._test_build_response(TEST_CAPABILITIES_RESPONSE)
        resp = cast(CapabilitiesResponse, resp)

        self.assertIn("ieco", resp._capabilities)
        self.assertIn("ieco_end", resp._capabilities)

        self.assertEqual(resp.ieco_cool, True)
        self.assertEqual(resp.ieco_heat, True)
        self.assertEqual(resp.ieco_number, 8)


class TestGetPropertiesCommand(unittest.TestCase):

    def test_payload(self) -> None:
        """Test that we encode properties payloads correctly."""
        # TODO this test is not based on a real world sample
        PROPS = [PropertyId.INDOOR_HUMIDITY, PropertyId.SWING_UD_ANGLE]

        # Build command
        command = GetPropertiesCommand(PROPS)

        # Fetch payload
        payload = command.tobytes()[10:-1]

        # Assert payload header looks correct
        self.assertEqual(payload[0], 0xB1)
        self.assertEqual(payload[1], len(PROPS))

        # Assert that property ID was packed correctly
        self.assertEqual(payload[2], PropertyId.INDOOR_HUMIDITY & 0xFF)
        self.assertEqual(payload[3], PropertyId.INDOOR_HUMIDITY >> 8 & 0xFF)


class TestSetPropertiesCommand(unittest.TestCase):

    def test_encode(self) -> None:
        """Test encoding of property values to bytes objects."""
        TEST_ENCODES = {
            # Breeze away: 0x02 - On, 0x01 - Off
            (PropertyId.BREEZE_AWAY, True): bytes([0x02]),
            (PropertyId.BREEZE_AWAY, False): bytes([0x01]),

            # Breezeless: Boolean
            (PropertyId.BREEZELESS, True): bytes([0x01]),
            (PropertyId.BREEZELESS, False): bytes([0x00]),

            # Breeze control: Passthru
            (PropertyId.BREEZE_CONTROL, 0x04): bytes([0x04]),
            (PropertyId.BREEZE_CONTROL, 0x00): bytes([0x00]),

            # Breeze away direction: Passthru
            (PropertyId.BREEZE_AWAY_DIRECTION, 0x02): bytes([0x02]),
            (PropertyId.BREEZE_AWAY_DIRECTION, 0x03): bytes([0x03]),

            # Buzzer/Sound: 0x01 - On, 0x00 - Off
            (PropertyId.BUZZER, True): bytes([0x01]),
            (PropertyId.BUZZER, False): bytes([0x00]),
            (PropertyId.SOUND, True): bytes([0x01]),
            (PropertyId.SOUND, False): bytes([0x00]),

            # IECO: 13 bytes ieco_frame, ieco_number, ieco_switch, ...
            (PropertyId.IECO, (1, True)): bytes([0, 1, 1]) + bytes(10),
            (PropertyId.IECO, (1, False)): bytes([0, 1, 0]) + bytes(10),

            # Cascade: 2 bytes wind_around, wind_around_ud
            (PropertyId.CASCADE, 0): bytes([0, 0]),
            (PropertyId.CASCADE, 1): bytes([1, 1]),
            (PropertyId.CASCADE, 2): bytes([1, 2]),

            # Fresh air: 3 bytes power, fan speed, fixed 0xFF
            (PropertyId.FRESH_AIR, 100): bytes([0x01, 0x64, 0xFF]),
            (PropertyId.FRESH_AIR, 60): bytes([0x01, 0x3C, 0xFF]),
            (PropertyId.FRESH_AIR, 0): bytes([0x00, 0x00, 0xFF]),

            # Out Silent: 0x03 - On, 0x00 - Off
            (PropertyId.OUT_SILENT, True): bytes([0x03]),
            (PropertyId.OUT_SILENT, False): bytes([0x00]),
        }

        for (prop, value), expected_data in TEST_ENCODES.items():
            self.assertEqual(prop.encode(value), expected_data, msg=f"""Encode {
                             repr(prop)}, Value: {value}, Expected: {expected_data}""")

        # Validate "unsupported" properties raise exceptions
        with self.assertRaisesRegex(NotImplementedError, ".* encode is not supported."):
            PropertyId.ANION.encode(True)

    def test_payload(self) -> None:
        """Test that we encode set properties payloads correctly."""
        # TODO this test is not based on a real world sample
        PROPS = {PropertyId.SWING_UD_ANGLE: 25, PropertyId.SWING_LR_ANGLE: 75}

        # Build command
        command = SetPropertiesCommand(PROPS)

        # Fetch payload
        payload = command.tobytes()[10:-1]

        # Assert payload header looks correct
        self.assertEqual(payload[0], 0xB0)
        self.assertEqual(payload[1], len(PROPS))

        # Assert that property ID was packed correctly
        self.assertEqual(payload[2], PropertyId.SWING_UD_ANGLE & 0xFF)
        self.assertEqual(payload[3], PropertyId.SWING_UD_ANGLE >> 8 & 0xFF)

        # Assert length is correct and data is correct
        self.assertEqual(payload[4], 1)
        self.assertEqual(payload[5], PROPS[PropertyId.SWING_UD_ANGLE])


class TestPropertiesResponse(_TestResponseBase):
    """Test properties response messages."""

    def test_decode(self) -> None:
        """Test decoding of bytes objects to property values."""
        TEST_DECODES = {
            # Breeze away 0x02 - On, 0x01 - Off
            (PropertyId.BREEZE_AWAY, bytes([0x02])): True,
            (PropertyId.BREEZE_AWAY, bytes([0x01])): False,

            # Breezeless: Boolean
            (PropertyId.BREEZELESS, bytes([0x01])): True,
            (PropertyId.BREEZELESS, bytes([0x00])): False,
            (PropertyId.BREEZELESS, bytes([0x02])): True,

            # Breeze control: Passthru
            (PropertyId.BREEZE_CONTROL, bytes([0x04])): 0x04,
            (PropertyId.BREEZE_CONTROL, bytes([0x00])): 0x00,

            # Breeze away direction: Passthru
            (PropertyId.BREEZE_AWAY_DIRECTION, bytes([0x02])): 0x02,
            (PropertyId.BREEZE_AWAY_DIRECTION, bytes([0x03])): 0x03,

            # Sound: 0x01 - On, 0x00 - Off
            (PropertyId.SOUND, bytes([0x01])): True,
            (PropertyId.SOUND, bytes([0x00])): False,

            # IECO: 2 bytes
            (PropertyId.IECO, bytes([0x00, 0x00])): False,
            (PropertyId.IECO, bytes([0x00, 0x01])): True,

            # Cascade: 2 bytes
            (PropertyId.CASCADE, bytes([0x00, 0x00])): 0,
            (PropertyId.CASCADE, bytes([0x01, 0x01])): 1,
            (PropertyId.CASCADE, bytes([0x01, 0x02])): 2,

            # Fresh air: 3 bytes power, fan speed, fixed 0xFF
            (PropertyId.FRESH_AIR, bytes([0x01, 0x64, 0xFF])): 100,
            (PropertyId.FRESH_AIR, bytes([0x01, 0x3C, 0xFF])): 60,
            (PropertyId.FRESH_AIR, bytes([0x00, 0x28, 0xFF])): 0,

            # Out Silent: 0x03 - On, 0x00 - Off
            (PropertyId.OUT_SILENT, bytes([0x03])): True,
            (PropertyId.OUT_SILENT, bytes([0x00])): False,
        }

        for (prop, data), expected_value in TEST_DECODES.items():
            self.assertEqual(prop.decode(data), expected_value, msg=f"""Decode {
                             repr(prop)}, Data: {data}, Expected: {expected_value}""")

        # Validate "unsupported" properties raise exceptions
        with self.assertRaisesRegex(NotImplementedError, ".* decode is not supported."):
            PropertyId.INDOOR_HUMIDITY.decode(bytes([1]))

    def test_properties_parsing(self) -> None:
        """Test we decode properties responses correctly."""
        # https://github.com/mill1000/midea-ac-py/issues/60#issuecomment-1936976587
        TEST_RESPONSE = bytes.fromhex(
            "aa21ac00000000000303b10409000001000a00000100150000012b1e020000005fa3")

        # Response contains an unsupported property so check the log for warnings
        with self.assertLogs("msmart", logging.WARNING) as log:
            resp = self._test_build_response(TEST_RESPONSE)

            self.assertRegex("\n".join(log.output),
                             "Unsupported property .*INDOOR_HUMIDITY.*")

        # Assert response is a correct type
        self.assertEqual(type(resp), PropertiesResponse)
        resp = cast(PropertiesResponse, resp)

        EXPECTED_RAW_PROPERTIES = {
            PropertyId.SWING_LR_ANGLE: 0,
            PropertyId.SWING_UD_ANGLE: 0,
        }
        # Ensure raw decoded properties match
        self.assertEqual(resp._properties, EXPECTED_RAW_PROPERTIES)

        # Check state
        self.assertEqual(resp.get_property(PropertyId.SWING_LR_ANGLE), 0)
        self.assertEqual(resp.get_property(PropertyId.SWING_UD_ANGLE), 0)

    def test_properties_ack(self) -> None:
        """Test we decode an acknowledgement from a set properties command correctly."""
        # https://github.com/mill1000/midea-msmart/issues/97#issuecomment-1949495900
        TEST_RESPONSE = bytes.fromhex(
            "aa18ac00000000000302b0020a0000013209001101000089a4")

        # Device did not support SWING_UD_ANGLE, check that an error was reported
        with self.assertLogs("msmart", logging.WARNING) as log:
            resp = self._test_build_response(TEST_RESPONSE)
            resp = cast(PropertiesResponse, resp)

            self.assertRegex(
                log.output[0], "Property .*SWING_UD_ANGLE.* failed, Result: 0x11.")

        # Assert response is a correct type
        self.assertEqual(type(resp), PropertiesResponse)

        EXPECTED_RAW_PROPERTIES = {
            PropertyId.SWING_LR_ANGLE: 50,
            PropertyId.SWING_UD_ANGLE: 0,
        }
        # Ensure raw decoded properties match
        self.assertEqual(resp._properties, EXPECTED_RAW_PROPERTIES)

        # Check state
        self.assertEqual(resp.get_property(PropertyId.SWING_LR_ANGLE), 50)
        self.assertEqual(resp.get_property(PropertyId.SWING_UD_ANGLE), 0)

    def test_properties_notify(self) -> None:
        """Test we ignore property notifications."""
        # https://github.com/mill1000/midea-msmart/issues/122
        TEST_RESPONSE = bytes.fromhex(
            "aa1aac00000000000205b50310060101090001010a000101dcbcb4")

        resp = self._test_build_response(TEST_RESPONSE)

        # Assert response is generic
        self.assertEqual(type(resp), Response)

    def test_properties_unknown_and_invalid(self) -> None:
        """Test we warn when decoding unknown properties and that invalid properties are not stored."""
        # https://github.com/mill1000/midea-ac-py/issues/128#issuecomment-2098342003
        TEST_RESPONSE = bytes.fromhex(
            "aa1bac00000000000202b0021e001004001000001a00000100000e18")

        with self.assertLogs("msmart", logging.WARNING) as log:
            resp = self._test_build_response(TEST_RESPONSE)
            resp = cast(PropertiesResponse, resp)

            # Check warning is generated for ID 0x001E
            self.assertRegex(log.output[0], "Unknown property ID 0x001E")

        # Assert response is a correct type
        self.assertEqual(type(resp), PropertiesResponse)

        # Assert that the buzzer property is not decoded
        self.assertIsNone(resp.get_property(PropertyId.BUZZER))

    def test_properties_execution_failed(self) -> None:
        """Test we error when decoding properties that had an execution error."""
        # https://github.com/mill1000/midea-msmart/issues/161#issuecomment-2282839178
        TEST_RESPONSE = bytes.fromhex(
            "aa18ac00000000000302b00243001101041a00000100002ce5")

        with self.assertLogs("msmart", logging.WARNING) as log:
            resp = self._test_build_response(TEST_RESPONSE)
            resp = cast(PropertiesResponse, resp)

            self.assertRegex(
                log.output[0], "Property .*BREEZE_CONTROL.* failed, Result: 0x11.")

        # Assert response is a correct type
        self.assertEqual(type(resp), PropertiesResponse)


class TestResponseConstruct(_TestResponseBase):
    """Test construction of responses from raw data."""

    def test_invalid_checksum(self) -> None:
        """Test that invalid checksums raise exceptions."""
        TEST_RESPONSE_BAD_CHECKSUM = bytes.fromhex(
            "aa14ac00000000000303b10109000001003c0000FF")

        with self.assertRaises(InvalidFrameException):
            Response.construct(TEST_RESPONSE_BAD_CHECKSUM)

    def test_properties_response_invalid_crc(self) -> None:
        """Test that PropertiesResponses with invalid CRCs are accepted."""
        # PropertiesResponse with invalid CRC
        # https://github.com/mill1000/midea-ac-py/issues/101#issuecomment-1994824924
        TEST_RESPONSE_PROPERTIES_BAD_CRC = bytes.fromhex(
            "aa14ac00000000000303b10109000001003c000042")
        # Mocked up StateResponse with invalid CRC
        TEST_RESPONSE_STATE_BAD_CRC = bytes.fromhex(
            "aa22ac00000000000303c0014566000000300010045eff00000000000000000069aa0c")

        # Assert that constructing a StateResponse with invalid CRC raises an exception
        with self.assertRaises(InvalidResponseException):
            resp = Response.construct(TEST_RESPONSE_STATE_BAD_CRC)

        # Now construct a PropertiesResponse with an invalid CRC
        resp = Response.construct(TEST_RESPONSE_PROPERTIES_BAD_CRC)

        self.assertIsNotNone(resp)
        self.assertEqual(type(resp), PropertiesResponse)

    def test_short_packet(self) -> None:
        """Test that a short frame raise exceptions."""
        # https://github.com/mill1000/midea-msmart/issues/234#issuecomment-3299199631
        TEST_RESPONSE_SHORT_FRAME = bytes.fromhex("01000000")

        with self.assertRaises(InvalidFrameException):
            Response.construct(TEST_RESPONSE_SHORT_FRAME)

    def test_invalid_device_type(self) -> None:
        """Test that responses with an incorrect device type raise exceptions."""
        # https://github.com/mill1000/midea-ac-py/issues/374#issuecomment-3240831784
        TEST_RESPONSE_TYPE_CC = bytes.fromhex(
            "aa63cc0000000000000301fe00000043005000728c8000bc00728c728c808000010141ff010203000603010000000000000001000103010000000000000000000001000100010000000000000000000000000001000200000100000101000102ff02ffa2")

        with self.assertRaises(InvalidFrameException):
            Response.construct(TEST_RESPONSE_TYPE_CC)


class TestSetFollowMeTemperatureCommand(unittest.TestCase):

    def test_payload_layout(self) -> None:
        """Test that the follow me temperature frame has the expected layout."""
        command = SetFollowMeTemperatureCommand()
        command.temperature = 23.0
        command.beep_on = False
        frame = command.tobytes()

        # Frame header and type
        self.assertEqual(frame[0], 0xAA)
        self.assertEqual(frame[2], DeviceType.AIR_CONDITIONER)
        self.assertEqual(frame[9], FrameType.QUERY)

        # Strip header, message id, CRC and checksum
        payload = frame[10:-3]
        self.assertEqual(len(payload), 11)

        # Fixed prefix
        self.assertEqual(payload[0:5], bytes([0x41, 0x23, 0x00, 0xFF, 0x01]))

        # 23 C -> 23 * 2 + 50 = 96
        self.assertEqual(payload[5], 96)

        # Remainder is zero padding
        self.assertEqual(payload[6:], bytes(5))

        # Whole frame validates
        Frame.validate(frame, DeviceType.AIR_CONDITIONER)

    def test_temperature_encoding(self) -> None:
        """Test temperature encoding, rounding and clamping."""
        encode = SetFollowMeTemperatureCommand()._encode_temperature

        # Standard Midea encoding T * 2 + 50
        self.assertEqual(encode(0), 50)
        self.assertEqual(encode(20), 90)
        self.assertEqual(encode(23.5), 97)
        self.assertEqual(encode(37), 124)

        # Rounds to nearest 0.5 C
        self.assertEqual(encode(23.2), encode(23.0))
        self.assertEqual(encode(23.3), encode(23.5))
        self.assertEqual(encode(23.7), encode(23.5))
        self.assertEqual(encode(23.8), encode(24.0))


class TestGetGroupDataCommand(unittest.TestCase):

    def test_group_command_payload(self) -> None:
        """Test that GetGroupDataCommand encodes the group number correctly."""
        for group in [1, 2, 4, 5, 7, 11]:
            # Build command
            command = GetGroupDataCommand(group)

            # Fetch payload
            payload = command.tobytes()[10:-1]
            self.assertIsNotNone(payload)

            # Assert group byte is set in payload[3]
            self.assertEqual(payload[3], 0x40 | group)


class TestGroupDataResponse(_TestResponseBase):
    """Test group data response messages."""

    def test_energy_usage(self) -> None:
        """Test we decode energy usage responses correctly."""
        TEST_RESPONSES = {
            # https://github.com/mill1000/midea-msmart/pull/116#issuecomment-2181633174
            (679.2, 0, 0): bytes.fromhex("aa1fac00000000000303c121014400067920000000000000000000000000aabf"),

            # https://github.com/mill1000/midea-msmart/pull/116#issuecomment-2191412432
            (5650.02, 1514.0, 0): bytes.fromhex("aa20ac00000000000203c121014400564a02640000000014ae0000000000041a22"),

            # https://github.com/mill1000/midea-msmart/pull/116#issuecomment-2218753545
            (None, None, None): bytes.fromhex("aa20ac00000000000303c1210144000000000000000000000000000000000843bc"),
        }

        for power, response in TEST_RESPONSES.items():
            resp = self._test_build_response(response)

            # Assert response is a correct type
            self.assertEqual(type(resp), Group4Response)
            resp = cast(Group4Response, resp)

            total, current, real_time = power

            self.assertEqual(resp.total_energy, total)
            self.assertEqual(resp.current_energy, current)
            self.assertEqual(resp.real_time_power, real_time)

    def test_binary_energy_usage(self) -> None:
        """Test we decode binary energy usage responses correctly."""
        TEST_RESPONSES = {
            # https://github.com/mill1000/midea-ac-py/issues/204#issuecomment-2314705021
            (150.4, .6, 279.5): bytes.fromhex("aa22ac00000000000803c1210144000005e00000000000000006000aeb000000487a5e"),

            # https://github.com/mill1000/midea-msmart/pull/116#issuecomment-2218753545
            (None, None, None): bytes.fromhex("aa20ac00000000000303c1210144000000000000000000000000000000000843bc"),
        }

        for power, response in TEST_RESPONSES.items():
            resp = self._test_build_response(response)

            # Assert response is a correct type
            self.assertEqual(type(resp), Group4Response)
            resp = cast(Group4Response, resp)

            total, current, real_time = power

            self.assertEqual(resp.total_energy_binary, total)
            self.assertEqual(resp.current_energy_binary, current)
            self.assertEqual(resp.real_time_power_binary, real_time)

    def test_humidity(self) -> None:
        """Test we decode humidity from group 5 responses correctly."""
        TEST_RESPONSES = {
            # Device supports humidity
            # https://github.com/mill1000/midea-msmart/pull/116#issuecomment-2218019069
            63: bytes.fromhex("aa20ac00000000000303c12101453f546c005d0a000000de1f0000ba9a0004af9c"),

            # Device does not support humidity
            # https://github.com/mill1000/midea-msmart/pull/116#issuecomment-2192724566
            None: bytes.fromhex("aa1fac00000000000303c1210145000000000000000000000000000000001aed"),
        }

        for humidity, response in TEST_RESPONSES.items():
            resp = self._test_build_response(response)

            # Assert response is a correct type
            self.assertEqual(type(resp), Group5Response)
            resp = cast(Group5Response, resp)

            self.assertEqual(resp.humidity, humidity)

    def test_defrost(self) -> None:
        """Test we decode defrost status from group 5 payloads correctly."""
        TEST_PAYLOADS = {
            # Defrosting state 1
            # https://github.com/mill1000/midea-msmart/issues/248#issue-4000765033
            bytes.fromhex("c12101451e4f2b5e003c01000000692900cf7e0001bb38"): True,

            # Not defrosting
            # https://github.com/mill1000/midea-msmart/issues/248#issuecomment-3982072261
            bytes.fromhex("c12101451e4dcf5e611f00000052ad2900cf7e0002"): False
        }

        for payload, defrost in TEST_PAYLOADS.items():
            with memoryview(payload) as mv_payload:
                resp = Group5Response(mv_payload)

            self.assertEqual(resp.defrost, defrost)

    def test_group1_response(self) -> None:
        """Test that Group1Response correctly parses outdoor unit performance data."""
        # Synthetic payload with known values
        # Group 1
        # compressor_frequency = 28 Hz
        # target_compressor_frequency = 29 Hz
        # compressor_current = 1 A
        # compressor_voltage = 232 V
        # T1 = 71 -> 20.5 C
        # T2 = 38 -> 4.0 C
        # T3 = 102 -> 26.0 C
        # T4 = 88 -> 19.0 C
        # discharge_pipe_temperature (TP) = 45 C
        TEST_PAYLOAD = bytes.fromhex(
            "c10000411c1d0001e800472666582d0000000000")

        with memoryview(TEST_PAYLOAD) as mv:
            resp = Group1Response(mv)

        self.assertEqual(resp.compressor_frequency, 28)
        self.assertEqual(resp.target_compressor_frequency, 29)
        self.assertEqual(resp.compressor_current, 1)
        self.assertEqual(resp.compressor_voltage, 232)
        self.assertEqual(resp.indoor_temperature, 20.5)
        self.assertEqual(resp.indoor_coil_temperature, 4.0)
        self.assertEqual(resp.outdoor_coil_temperature, 26.0)
        self.assertEqual(resp.outdoor_temperature, 19.0)
        self.assertEqual(resp.discharge_pipe_temperature, 45)

    def test_group2_response(self) -> None:
        """Test that Group2Response correctly parses indoor fan speed."""
        # Group 2
        # target_indoor_fan_speed = 416
        # indoor_fan_speed = 424
        # water_pump_running = True
        TEST_PAYLOAD = bytes.fromhex(
            "c100004234350000100000000000000000000000")

        with memoryview(TEST_PAYLOAD) as mv:
            resp = Group2Response(mv)

        self.assertEqual(resp.target_indoor_fan_speed, 416)
        self.assertEqual(resp.indoor_fan_speed, 424)
        self.assertTrue(resp.water_pump_running)

    def test_group7_response(self) -> None:
        """Test that Group7Response correctly parses outdoor unit power."""
        # Group 7
        # power = payload[10] + 256 * payload[11] = 13 + 256 = 269
        TEST_PAYLOAD = bytes.fromhex(
            "c10000470000000000000d010000000000000000")

        with memoryview(TEST_PAYLOAD) as mv:
            resp = Group7Response(mv)

        self.assertEqual(resp.outdoor_unit_power, 269)

    def test_group11_response(self) -> None:
        """Test that Group11Response correctly parses louvers angles."""
        # Group 11
        # horizontal_louvers_angle = 72
        # vertical_louvers_angle = 240
        TEST_PAYLOAD = bytes.fromhex(
            "c100004b0064006400486400f000000000000000")

        with memoryview(TEST_PAYLOAD) as mv:
            resp = Group11Response(mv)

        self.assertEqual(resp.horizontal_louvers_angle, 72)
        self.assertEqual(resp.vertical_louvers_angle, 240)


if __name__ == "__main__":
    unittest.main()
