import logging
import unittest
from unittest.mock import MagicMock, patch

from .command import (CapabilitiesResponse, GetGroupDataCommand,
                      GetPropertiesCommand, GetStateCommand, Group1Response,
                      Group2Response, Group4Response, Group5Response,
                      Group7Response, Group11Response, PropertiesResponse,
                      Response, StateResponse)
from .device import AirConditioner as AC
from .device import PropertyId


class TestDeviceEnums(unittest.TestCase):
    """Test device specific enum handling."""

    def _test_enum_members(self, enum_cls):
        """Check each enum member can be converted back to itself."""

        # Test each member of the enum
        for enum in enum_cls.list():
            # Test that fetching enum from name returns the same enum
            e_from_name = enum_cls.get_from_name(enum.name)
            self.assertEqual(e_from_name, enum)
            self.assertIsInstance(e_from_name, enum_cls)

            # Test that fetching enum from value returns the same enum
            e_from_value = enum_cls.get_from_value(enum.value)
            self.assertEqual(e_from_value, enum)
            self.assertIsInstance(e_from_value, enum_cls)

    def _test_enum_fallback(self, enum_cls) -> None:
        """Test enum fallback behavior"""

        # Test fall back behavior to "OFF"
        enum = enum_cls.get_from_name("INVALID_NAME")
        self.assertEqual(enum, enum_cls.DEFAULT)
        self.assertIsInstance(enum, enum_cls)

        # Test fall back behavior to "OFF"
        enum = enum_cls.get_from_value(1234567)
        self.assertEqual(enum, enum_cls.DEFAULT)
        self.assertIsInstance(enum, enum_cls)

        # Test that converting from None works
        enum = enum_cls.get_from_value(None)
        self.assertEqual(enum, enum_cls.DEFAULT)
        self.assertIsInstance(enum, enum_cls)

        enum = enum_cls.get_from_name(None)
        self.assertEqual(enum, enum_cls.DEFAULT)
        self.assertIsInstance(enum, enum_cls)

        enum = enum_cls.get_from_name("")
        self.assertEqual(enum, enum_cls.DEFAULT)
        self.assertIsInstance(enum, enum_cls)

    def test_device_enums(self) -> None:
        """Test AuxHeatMode enum conversion from value/name."""

        ENUM_CLASSES = [AC.AuxHeatMode, AC.BreezeAwayDirection, AC.BreezeMode,
                        AC.FanSpeed, AC.OperationalMode,
                        AC.RateSelect, AC.SwingAngle, AC.SwingMode]

        for enum_cls in ENUM_CLASSES:
            # Test conversion to/from enum members
            self._test_enum_members(enum_cls)

            # Test default fallback
            self._test_enum_fallback(enum_cls)


class TestUpdateStateFromResponse(unittest.TestCase):
    """Test updating device state from responses."""

    def test_state_response(self) -> None:
        """Test parsing of StateResponses into device state."""

        # V3 state response
        TEST_RESPONSE = bytes.fromhex(
            "aa23ac00000000000303c00145660000003c0010045c6b20000000000000000000020d79")

        resp = Response.construct(TEST_RESPONSE)
        self.assertIsNotNone(resp)

        # Assert response is a state response
        self.assertEqual(type(resp), StateResponse)

        # Create a dummy device and process the response
        device = AC(0, 0, 0)
        device._update_state(resp)

        # Assert state is expected
        self.assertEqual(device.target_temperature, 21.0)
        self.assertEqual(device.indoor_temperature, 21.0)
        self.assertEqual(device.outdoor_temperature, 28.5)

        self.assertEqual(device.eco, True)
        self.assertEqual(device.turbo, False)
        self.assertEqual(device.freeze_protection, False)
        self.assertEqual(device.sleep, False)

        self.assertEqual(device.operational_mode, AC.OperationalMode.COOL)
        self.assertEqual(device.fan_speed, AC.FanSpeed.AUTO)
        self.assertEqual(device.swing_mode, AC.SwingMode.VERTICAL)

    def test_timer_properties(self) -> None:
        """Test the timer property getters/setters and their clamping."""
        device = AC(0, 0, 0)

        # Default disabled
        self.assertEqual(device.on_timer, 0)
        self.assertEqual(device.off_timer, 0)

        device.on_timer = 90
        device.off_timer = 30
        self.assertEqual(device.on_timer, 90)
        self.assertEqual(device.off_timer, 30)

        # Negative values are clamped to 0 (disabled)
        device.on_timer = -10
        self.assertEqual(device.on_timer, 0)

        # Values above 24 hours are clamped
        device.off_timer = 99999
        self.assertEqual(device.off_timer, 24 * 60)

    def test_timer_state_response(self) -> None:
        """Test that timer state from a response is reflected on the device."""
        # Raw state response with power-on 90 min and power-off 30 min timers
        TEST_RESPONSE = bytearray.fromhex(
            "c00181668682ff3c0000006156050036000000000000004a")

        with memoryview(bytes(TEST_RESPONSE)) as mv_payload:
            resp = StateResponse(mv_payload)

        device = AC(0, 0, 0)
        device._update_state(resp)

        self.assertEqual(device.on_timer, 90)
        self.assertEqual(device.off_timer, 30)

    def test_properties_response(self) -> None:
        """Test parsing of PropertiesResponse into device state."""
        # https://github.com/mill1000/midea-ac-py/issues/60#issuecomment-1936976587
        TEST_RESPONSE = bytes.fromhex(
            "aa21ac00000000000303b10409000001000a00000100150000012b1e020000005fa3")

        # Create a dummy device
        device = AC(0, 0, 0)

        # Set some properties
        device.horizontal_swing_angle = AC.SwingAngle.POS_5
        device.vertical_swing_angle = AC.SwingAngle.POS_5

        # Response contains an unsupported property so check the log for warnings
        with self.assertLogs("msmart", logging.WARNING) as log:
            resp = Response.construct(TEST_RESPONSE)

            self.assertRegex("\n".join(log.output),
                             "Unsupported property .*INDOOR_HUMIDITY.*")

        # Assert response is a state response
        self.assertIsNotNone(resp)
        self.assertEqual(type(resp), PropertiesResponse)

        # Process the response
        device._update_state(resp)

        # Assert state is expected
        self.assertEqual(device.horizontal_swing_angle, AC.SwingAngle.OFF)
        self.assertEqual(device.vertical_swing_angle, AC.SwingAngle.OFF)

    def test_properties_ack_response(self) -> None:
        """Test parsing of PropertiesResponse from SetProperties command into device state."""
        # https://github.com/mill1000/midea-msmart/issues/97#issuecomment-1949495900
        TEST_RESPONSE = bytes.fromhex(
            "aa18ac00000000000302b0020a0000013209001101000089a4")

        # Create a dummy device
        device = AC(0, 0, 0)

        # Set some properties
        device.horizontal_swing_angle = AC.SwingAngle.OFF
        device.vertical_swing_angle = AC.SwingAngle.OFF

        # Device did not support SWING_UD_ANGLE, check that an error was reported
        with self.assertLogs("msmart", logging.WARNING) as log:
            resp = Response.construct(TEST_RESPONSE)
            self.assertIsNotNone(resp)

            self.assertRegex(
                log.output[0], "Property .*SWING_UD_ANGLE.* failed, Result: 0x11.")

        # Assert response is a state response
        self.assertEqual(type(resp), PropertiesResponse)

        # Process the response
        device._update_state(resp)

        # Assert state is expected
        self.assertEqual(device.horizontal_swing_angle, AC.SwingAngle.POS_3)
        self.assertEqual(device.vertical_swing_angle, AC.SwingAngle.OFF)

    def test_properties_missing_field(self) -> None:
        """Test parsing of PropertiesResponse that only contains some properties."""
        # https://github.com/mill1000/midea-msmart/issues/97#issuecomment-1949495900
        TEST_RESPONSE = bytes.fromhex(
            "aa13ac00000000000303b1010a0000013200c884")

        # Create a dummy device
        device = AC(0, 0, 0)

        # Set some properties
        device.horizontal_swing_angle = AC.SwingAngle.POS_5
        device.vertical_swing_angle = AC.SwingAngle.POS_5

        # Construct and assert response
        resp = Response.construct(TEST_RESPONSE)
        self.assertIsNotNone(resp)

        # Assert response is a state response
        self.assertEqual(type(resp), PropertiesResponse)

        # Process response
        device._update_state(resp)

        # Assert that only the properties in the response are updated
        self.assertEqual(device.horizontal_swing_angle, AC.SwingAngle.POS_3)

        # Assert other properties are untouched
        self.assertEqual(device.vertical_swing_angle, AC.SwingAngle.POS_5)

    def test_properties_breeze(self) -> None:
        """Test parsing of breeze properties from Breezeless device."""
        TEST_RESPONSES = {
            # https://github.com/mill1000/midea-msmart/issues/150#issuecomment-2264720231
            # Breezeless device in Breeze Away mode
            bytes.fromhex("aa1cac00000000000303b103430000010218000001004200000000cf0e"): (True, False, False),

            # https://github.com/mill1000/midea-msmart/issues/150#issuecomment-2262226032
            # Non-breezeless device in Breeze Away mode
            bytes.fromhex("aa1bac00000000000303b1034300000018000000420000010200914e"): (True, False, False),

            # https://github.com/mill1000/midea-msmart/issues/150#issuecomment-2262221251
            # Breezeless device in Breeze Mild mode
            bytes.fromhex("aa1cac00000000000303b1034300000103180000010042000000001ac2"): (False, True, False),
            # Breezeless device in Breezeless mode
            bytes.fromhex("aa1cac00000000000303b10343000001041800000101420000000034a6"): (False, False, True),
        }

        for response, state in TEST_RESPONSES.items():
            resp = Response.construct(response)
            self.assertIsNotNone(resp)

            # Assert response is a state response
            self.assertEqual(type(resp), PropertiesResponse)

            # Create a dummy device and process the response
            device = AC(0, 0, 0)
            device._update_state(resp)

            breeze_away, breeze_mild, breezeless = state

            # Assert state is expected
            self.assertEqual(device.breeze_away, breeze_away)
            self.assertEqual(device.breeze_mild, breeze_mild)
            self.assertEqual(device.breezeless, breezeless)

    def test_properties_fresh_air(self) -> None:
        """Test parsing of fresh air properties."""
        TEST_RESPONSES = {
            # Real captures from a Midea Gaia (12HRFN8-I), property 0x004B.
            # On, payload 01 50 52 -> power on, fan speed 0x50 (80 = High)
            bytes.fromhex("aa15ac00000000000303b1014b000003015052001680"):
                AC.FreshAirFanSpeed.HIGH,
            # Off, payload 00 28 4f -> power off. Note the device still reports a
            # non-zero speed byte (0x28) when off, so OFF is gated on the power byte.
            bytes.fromhex("aa15ac00000000000303b1014b00000300284f00368c"):
                AC.FreshAirFanSpeed.OFF,
        }

        for response, expected in TEST_RESPONSES.items():
            resp = Response.construct(response)
            self.assertIsNotNone(resp)
            self.assertEqual(type(resp), PropertiesResponse)

            # Create a dummy device and process the response
            device = AC(0, 0, 0)
            device._update_state(resp)

            self.assertEqual(device.fresh_air_fan_speed, expected)

    def test_energy_usage_response(self) -> None:
        """Test parsing of Group4Response into device state."""
        TEST_RESPONSES = {
            # https://github.com/mill1000/midea-msmart/pull/116#issuecomment-2191412432
            (5650.02, 1514.0, 0): bytes.fromhex("aa20ac00000000000203c121014400564a02640000000014ae0000000000041a22"),

            # https://github.com/mill1000/midea-msmart/pull/116#issuecomment-2218753545
            (None, None, None): bytes.fromhex("aa20ac00000000000303c1210144000000000000000000000000000000000843bc"),
        }

        for power, response in TEST_RESPONSES.items():
            resp = Response.construct(response)
            self.assertIsNotNone(resp)

            # Assert response is a state response
            self.assertEqual(type(resp), Group4Response)

            # Create a dummy device and process the response
            device = AC(0, 0, 0)
            device._update_state(resp)

            total, current, real_time = power

            # Assert state is expected
            self.assertEqual(device.get_total_energy_usage(
                AC.EnergyDataFormat.BCD), total)
            self.assertEqual(device.get_current_energy_usage(
                AC.EnergyDataFormat.BCD), current)
            self.assertEqual(device.get_real_time_power_usage(
                AC.EnergyDataFormat.BCD), real_time)

    def test_binary_energy_usage_response(self) -> None:
        """Test parsing of Group4Response into device state with binary format."""
        TEST_RESPONSES = {
            # https://github.com/mill1000/midea-ac-py/issues/204#issuecomment-2314705021
            (150.4, .6, 279.5): bytes.fromhex("aa22ac00000000000803c1210144000005e00000000000000006000aeb000000487a5e"),

            # https://github.com/mill1000/midea-msmart/pull/116#issuecomment-2218753545
            (None, None, None): bytes.fromhex("aa20ac00000000000303c1210144000000000000000000000000000000000843bc"),
        }

        for power, response in TEST_RESPONSES.items():
            resp = Response.construct(response)
            self.assertIsNotNone(resp)

            # Assert response is a state response
            self.assertEqual(type(resp), Group4Response)

            # Create a dummy device and process the response
            device = AC(0, 0, 0)

            # Update state with response
            device._update_state(resp)

            total, current, real_time = power

            # Assert state is expected
            self.assertEqual(device.get_total_energy_usage(
                AC.EnergyDataFormat.BINARY), total)
            self.assertEqual(device.get_current_energy_usage(
                AC.EnergyDataFormat.BINARY), current)
            self.assertEqual(device.get_real_time_power_usage(
                AC.EnergyDataFormat.BINARY), real_time)

    def test_humidity_response(self) -> None:
        """Test parsing of humidity data in Group5Response into device state."""
        TEST_RESPONSES = {
            # Device supports humidity
            # https://github.com/mill1000/midea-msmart/pull/116#issuecomment-2218019069
            63: bytes.fromhex("aa20ac00000000000303c12101453f546c005d0a000000de1f0000ba9a0004af9c"),

            # Device does not support humidity
            # https://github.com/mill1000/midea-msmart/pull/116#issuecomment-2192724566
            None: bytes.fromhex("aa1fac00000000000303c1210145000000000000000000000000000000001aed"),
        }

        for humidity, response in TEST_RESPONSES.items():
            resp = Response.construct(response)
            self.assertIsNotNone(resp)

            # Assert response is a state response
            self.assertEqual(type(resp), Group5Response)

            # Create a dummy device and process the response
            device = AC(0, 0, 0)
            device._update_state(resp)

            # Assert state is expected
            self.assertEqual(device.indoor_humidity, humidity)

    def test_group1_response(self) -> None:
        """Test parsing of Group data 1 into device state."""
        # Synthetic payload with known values
        # Group 1
        # compressor_frequency = 35
        # target_compressor_frequency = 36
        # compressor_current = 4
        # compressor_voltage = 230
        # T1 = 21.0
        # T2 = 8.0
        # T3 = 45.0
        # T4 = 12.0
        # TP = 55
        TEST_PAYLOAD = bytes.fromhex(
            "c100004123240004e600482e8c4a370000000000")

        with memoryview(TEST_PAYLOAD) as mv:
            resp = Group1Response(mv)

        # Create a dummy device and process the response
        device = AC(0, 0, 0)
        device._update_state(resp)

        self.assertEqual(device.compressor_frequency, 35)
        self.assertEqual(device.target_compressor_frequency, 36)
        self.assertEqual(device.compressor_current, 4)
        self.assertEqual(device.compressor_voltage, 230)
        # self.assertEqual(device.indoor_temperature, 21.0)
        self.assertEqual(device.indoor_coil_temperature, 8.0)
        self.assertEqual(device.outdoor_coil_temperature, 45.0)
        # self.assertEqual(device.outdoor_temperature, 12.0)
        self.assertEqual(device.discharge_pipe_temperature, 55)

    def test_group2_response(self) -> None:
        """Test parsing of Group data 2 into device state."""
        # Synthetic payload with known values
        # Group 2
        # target_indoor_fan_speed = 416
        # indoor_fan_speed = 424,
        # water_pump_running = True
        TEST_PAYLOAD = bytes.fromhex(
            "C100004234350000100000000000000000000000")

        with memoryview(TEST_PAYLOAD) as mv:
            resp = Group2Response(mv)

        # Create a dummy device and process the response
        device = AC(0, 0, 0)
        device._update_state(resp)

        self.assertEqual(device.target_indoor_fan_speed, 416)
        self.assertEqual(device.indoor_fan_speed, 424)
        self.assertTrue(device.water_pump_running)

    def test_group7_response(self) -> None:
        """Test that _update_state() correctly stores Group 7 outdoor unit power."""
        # Synthetic payload with known values
        # Group 7
        # outdoor_unit_power = 269
        TEST_PAYLOAD = bytes.fromhex(
            "C10000470000000000000D010000000000000000")

        with memoryview(TEST_PAYLOAD) as mv:
            resp = Group7Response(mv)

        # Create a dummy device and process the response
        device = AC(0, 0, 0)
        device._update_state(resp)

        self.assertEqual(device.outdoor_unit_power, 269)

    def test_group11_response(self) -> None:
        """Test that _update_state() correctly stores Group 11 louvers angles."""
        # Synthetic payload with known values
        # Group 11
        # horizontal_louvers_angle = 72
        # vertical_louvers_angle = 240
        TEST_PAYLOAD = bytes.fromhex(
            "c100004b0064006400486400f000000000000000")

        with memoryview(TEST_PAYLOAD) as mv:
            resp = Group11Response(mv)

        # Create a dummy device and process the response
        device = AC(0, 0, 0)
        device._update_state(resp)

        self.assertEqual(device.horizontal_louvers_angle, 72)
        self.assertEqual(device.vertical_louvers_angle, 240)


class TestCapabilities(unittest.TestCase):
    """Test parsing of CapabilitiesResponse into device capabilities."""

    def test_general_capabilities(self) -> None:
        """Test general device capabilities."""
        # Device with numerous supported features
        # https://github.com/mill1000/midea-msmart/issues/150#issuecomment-2276158338
        CAPABILITIES_PAYLOAD_0 = bytes.fromhex(
            "b50a12020101430001011402010115020101160201001a020101100201011f020103250207203c203c203c05400001000100")
        CAPABILITIES_PAYLOAD_1 = bytes.fromhex(
            "b5051e020101130201012202010019020100390001010000")

        # Create a dummy device and process the response
        device = AC(0, 0, 0)

        # Parse capability payloads
        with memoryview(CAPABILITIES_PAYLOAD_0) as payload0, memoryview(CAPABILITIES_PAYLOAD_1) as payload1:
            resp0 = CapabilitiesResponse(payload0)
            resp1 = CapabilitiesResponse(payload1)

            resp0.merge(resp1)
            device._update_capabilities(resp0)

        self.assertCountEqual(device.supported_operation_modes, [AC.OperationalMode.AUTO,
                                                                 AC.OperationalMode.COOL,
                                                                 AC.OperationalMode.DRY,
                                                                 AC.OperationalMode.FAN_ONLY,
                                                                 AC.OperationalMode.HEAT,
                                                                 AC.OperationalMode.SMART_DRY])

        self.assertCountEqual(device.supported_swing_modes, [AC.SwingMode.OFF,
                                                             AC.SwingMode.BOTH,
                                                             AC.SwingMode.HORIZONTAL,
                                                             AC.SwingMode.VERTICAL])

        self.assertEqual(device.supports_custom_fan_speed, True)
        self.assertCountEqual(device.supported_fan_speeds, [AC.FanSpeed.SILENT,
                                                            AC.FanSpeed.LOW,
                                                            AC.FanSpeed.MEDIUM,
                                                            AC.FanSpeed.HIGH,
                                                            AC.FanSpeed.MAX,  # Supports custom
                                                            AC.FanSpeed.MIN,  # Supports custom
                                                            AC.FanSpeed.AUTO,
                                                            ])

        self.assertEqual(device.supports_humidity, True)
        self.assertEqual(device.supports_target_humidity, True)

        self.assertEqual(device.supports_purifier, True)
        self.assertEqual(device.supports_self_clean, True)

        self.assertEqual(device.supports_eco, True)
        self.assertEqual(device.supports_freeze_protection, True)
        self.assertEqual(device.supports_turbo, True)

    def test_rate_select(self) -> None:
        """Test rate select device capability."""
        # https://github.com/mill1000/midea-msmart/issues/148#issuecomment-2273549806
        CAPABILITIES_PAYLOAD_0 = bytes.fromhex(
            "b50a1202010114020101150201001e020101170201021a02010110020101250207203c203c203c0024020101480001010101")
        CAPABILITIES_PAYLOAD_1 = bytes.fromhex(
            "b5071f0201002c020101160201043900010151000101e3000101130201010002")

        # Create a dummy device and process the response
        device = AC(0, 0, 0)

        # Parse capability payloads
        with memoryview(CAPABILITIES_PAYLOAD_0) as payload0, memoryview(CAPABILITIES_PAYLOAD_1) as payload1:
            resp0 = CapabilitiesResponse(payload0)
            resp1 = CapabilitiesResponse(payload1)

            resp0.merge(resp1)
            device._update_capabilities(resp0)

        self.assertCountEqual(device.supported_rate_selects, [AC.RateSelect.OFF,
                                                              AC.RateSelect.GEAR_75,
                                                              AC.RateSelect.GEAR_50
                                                              ])

        # TODO find device with 5 levels of rate select

    def test_ieco(self) -> None:
        """Test ieco cool-only device capability."""
        # https://github.com/mill1000/midea-msmart/issues/148#issuecomment-2271734098
        CAPABILITIES_PAYLOAD = bytes.fromhex(
            "b5071f0201002c020101160201043900010151000101e3000101130201010002")

        device = AC(0, 0, 0)
        with memoryview(CAPABILITIES_PAYLOAD) as payload:
            resp = CapabilitiesResponse(payload)
            device._update_capabilities(resp)

        self.assertEqual(device.supports_ieco_cool, True)
        self.assertEqual(device.supports_ieco_heat, False)
        self.assertEqual(device.supports_ieco, True)

    def test_ieco_ecomaster(self) -> None:
        """Test ieco ECOMaster device capability (both cool and heat)."""
        # https://github.com/mill1000/midea-ac-py/issues/426#issue-4693037160
        CAPABILITIES_PAYLOAD = bytes.fromhex(
            "b50f120201001402010015020101160201041a02010110020101250207203c203c203c002402010151000101e3000208086700010495000101980001017c000100cd0001000100")

        device = AC(0, 0, 0)
        with memoryview(CAPABILITIES_PAYLOAD) as payload:
            resp = CapabilitiesResponse(payload)
            device._update_capabilities(resp)

        self.assertEqual(device.supports_ieco_cool, True)
        self.assertEqual(device.supports_ieco_heat, True)
        self.assertEqual(device.supports_ieco, True)

    def test_breeze_modes(self) -> None:
        """Test breeze mode capabilities."""
        # "Modern" breezeless device with "breeze control" i.e. breeze away, breeze mild and breezeless.
        # https://github.com/mill1000/midea-msmart/issues/150#issuecomment-2276158338
        CAPABILITIES_PAYLOAD_0 = bytes.fromhex(
            "b50a12020101430001011402010115020101160201001a020101100201011f020103250207203c203c203c05400001000100")
        CAPABILITIES_PAYLOAD_1 = bytes.fromhex(
            "b5051e020101130201012202010019020100390001010000")

        # Create a dummy device and process the response
        device = AC(0, 0, 0)

        # Parse capability payloads
        with memoryview(CAPABILITIES_PAYLOAD_0) as payload0, memoryview(CAPABILITIES_PAYLOAD_1) as payload1:
            resp0 = CapabilitiesResponse(payload0)
            resp1 = CapabilitiesResponse(payload1)

            resp0.merge(resp1)
            device._update_capabilities(resp0)

        self.assertEqual(device.supports_breeze_away, True)
        self.assertEqual(device.supports_breeze_mild, True)
        self.assertEqual(device.supports_breezeless, True)

        # Device with only breeze away
        # https://github.com/mill1000/midea-msmart/issues/150#issuecomment-2259796473
        CAPABILITIES_PAYLOAD_0 = bytes.fromhex(
            "b50912020101180001001402010115020101160201001a020101100201011f020103250207203c203c203c050100")
        CAPABILITIES_PAYLOAD_1 = bytes.fromhex(
            "b5091e0201011302010122020100190201003900010142000101090001010a000101300001010000")

        # Parse capability payloads
        with memoryview(CAPABILITIES_PAYLOAD_0) as payload0, memoryview(CAPABILITIES_PAYLOAD_1) as payload1:
            resp0 = CapabilitiesResponse(payload0)
            resp1 = CapabilitiesResponse(payload1)

            resp0.merge(resp1)
            device._update_capabilities(resp0)

        self.assertEqual(device.supports_breeze_away, True)
        self.assertEqual(device.supports_breeze_mild, False)
        self.assertEqual(device.supports_breezeless, False)

        # "Legacy" breezeless device with only breezeless.
        # https://github.com/mill1000/midea-ac-py/issues/186#issuecomment-2249023972
        CAPABILITIES_PAYLOAD_0 = bytes.fromhex(
            "b50912020101180001011402010115020101160201001a020101100201011f020103250207203c203c203c050100")
        CAPABILITIES_PAYLOAD_1 = bytes.fromhex(
            "b5041e0201011302010122020100190201000000")

        # Parse capability payloads
        with memoryview(CAPABILITIES_PAYLOAD_0) as payload0, memoryview(CAPABILITIES_PAYLOAD_1) as payload1:
            resp0 = CapabilitiesResponse(payload0)
            resp1 = CapabilitiesResponse(payload1)

            resp0.merge(resp1)
            device._update_capabilities(resp0)

        self.assertEqual(device.supports_breeze_away, False)
        self.assertEqual(device.supports_breeze_mild, False)
        self.assertEqual(device.supports_breezeless, True)

    def test_fresh_air(self) -> None:
        """Test fresh air capability detection."""
        # Device that advertises fresh air support (capability 0x004B == 1).
        # Captured from a Midea Gaia (12HRFN8-I) which reports it on the 2nd page.
        TEST_PAYLOADS = {
            bytes.fromhex("b5014b000101"): True,
            bytes.fromhex("b5014b000100"): False
        }

        device = AC(0, 0, 0)

        for payload, expected in TEST_PAYLOADS.items():
            with memoryview(payload) as payload_mv:
                device._update_capabilities(CapabilitiesResponse(payload_mv))

            self.assertEqual(device.supports_fresh_air, expected)

    def test_aux_heat(self) -> None:
        """Test aux heat mode capabilities."""

        # https://github.com/mill1000/midea-ac-py/issues/297#issuecomment-2622720960
        CAPABILITIES_PAYLOAD_0 = bytes.fromhex(
            "b50514020109150201021a020101250207203c203c203c00340201010100")
        CAPABILITIES_PAYLOAD_1 = bytes.fromhex(
            "b508100201051f0201003000010013020100190201013900010093000101940001010000")

        # Create a dummy device and process the response
        device = AC(0, 0, 0)

        # Parse capability payloads
        with memoryview(CAPABILITIES_PAYLOAD_0) as payload0, memoryview(CAPABILITIES_PAYLOAD_1) as payload1:
            resp0 = CapabilitiesResponse(payload0)
            resp1 = CapabilitiesResponse(payload1)

            resp0.merge(resp1)
            device._update_capabilities(resp0)

        self.assertEqual(device.supported_aux_modes, [
                         AC.AuxHeatMode.OFF, AC.AuxHeatMode.AUX_HEAT, AC.AuxHeatMode.AUX_ONLY])

    def test_out_silent(self) -> None:
        """Test out silent capability."""
        CAPABILITIES_PAYLOAD_0 = bytes.fromhex(
            "b5081f0201002c020101160201043900010151000101e300010113020101cd000103000236")

        # Create a dummy device and process the response
        device = AC(0, 0, 0)

        # Parse capability payloads
        with memoryview(CAPABILITIES_PAYLOAD_0) as payload0:
            resp0 = CapabilitiesResponse(payload0)

            device._update_capabilities(resp0)

        self.assertEqual(device.supports_out_silent, True)


class TestSetState(unittest.IsolatedAsyncioTestCase):
    """Test setting device state."""

    def test_properties_breeze_control(self) -> None:
        """Test setting breeze properties with breeze control."""

        # Create dummy device with breeze control
        device = AC(0, 0, 0)
        device._capabilities.set(AC.Capability.BREEZE_CONTROL)

        # Enable a breeze mode
        device.breeze_mild = True

        # Assert state is expected
        self.assertEqual(device.breeze_away, False)
        self.assertEqual(device.breeze_mild, True)
        self.assertEqual(device.breezeless, False)

        # Assert correct property is being updated
        self.assertIn(PropertyId.BREEZE_CONTROL, device._updated_properties)

        # Switch to a different breeze mode
        device.breezeless = True

        # Assert state is expected
        self.assertEqual(device.breeze_away, False)
        self.assertEqual(device.breeze_mild, False)
        self.assertEqual(device.breezeless, True)

        # Assert correct property is being updated
        self.assertIn(PropertyId.BREEZE_CONTROL, device._updated_properties)
        self.assertNotIn(PropertyId.BREEZELESS, device._updated_properties)

    def test_properties_breezeless(self) -> None:
        """Test setting breezeless property without breeze control."""

        # Create dummy device with breeze control
        device = AC(0, 0, 0)
        device._capabilities.set(AC.Capability.BREEZELESS)

        # Enable breezeless
        device.breezeless = True

        # Assert state is expected
        self.assertEqual(device.breeze_away, False)
        self.assertEqual(device.breeze_mild, False)
        self.assertEqual(device.breezeless, True)

        # Assert correct property is being updated
        self.assertIn(PropertyId.BREEZELESS, device._updated_properties)
        self.assertNotIn(PropertyId.BREEZE_CONTROL, device._updated_properties)

    def test_properties_breeze_away(self) -> None:
        """Test setting breeze away property without breeze control."""

        # Create dummy device with breeze control
        device = AC(0, 0, 0)
        device._capabilities.set(AC.Capability.BREEZE_AWAY)

        # Enable breezeless
        device.breeze_away = True

        # Assert state is expected
        self.assertEqual(device.breeze_away, True)
        self.assertEqual(device.breeze_mild, False)
        self.assertEqual(device.breezeless, False)

        # Assert correct property is being updated
        self.assertIn(PropertyId.BREEZE_AWAY, device._updated_properties)
        self.assertNotIn(PropertyId.BREEZE_CONTROL, device._updated_properties)

    def test_properties_breeze_away_direction(self) -> None:
        """Test setting breeze away direction property without breeze control."""

        # Create dummy device with breeze away direction
        device = AC(0, 0, 0)
        device._capabilities.set(AC.Capability.BREEZE_AWAY_DIRECTION)
        device._capabilities.set(AC.Capability.BREEZE_AWAY)

        # Set breeze away direction
        device.breeze_away_direction = AC.BreezeAwayDirection.DOWN

        self.assertEqual(
            device.breeze_away_direction, AC.BreezeAwayDirection.DOWN)

        self.assertIn(
            PropertyId.BREEZE_AWAY_DIRECTION, device._updated_properties)
        self.assertIn(PropertyId.BREEZE_AWAY, device._updated_properties)
        self.assertNotIn(PropertyId.BREEZE_CONTROL, device._updated_properties)

    def test_properties_breeze_away_direction_breeze_control(self) -> None:
        """Test setting breeze away direction on a breeze control device."""

        # Create dummy device with breeze control
        device = AC(0, 0, 0)
        device._capabilities.set(AC.Capability.BREEZE_AWAY_DIRECTION)
        device._capabilities.set(AC.Capability.BREEZE_CONTROL)

        # Set breeze away direction
        device.breeze_away_direction = AC.BreezeAwayDirection.DOWN

        self.assertEqual(
            device.breeze_away_direction, AC.BreezeAwayDirection.DOWN)

        self.assertIn(
            PropertyId.BREEZE_AWAY_DIRECTION, device._updated_properties)
        self.assertIn(PropertyId.BREEZE_CONTROL, device._updated_properties)
        self.assertNotIn(PropertyId.BREEZE_AWAY, device._updated_properties)

    def test_properties_flash(self) -> None:
        """Test setting flash cool/heat property."""

        # Create dummy device with flash
        device = AC(0, 0, 0)
        device._capabilities.set(AC.Capability.FLASH)

        # Enable flash cool/heat
        device.flash = True

        # Assert state is expected
        self.assertEqual(device.flash, True)

        # Assert correct property is being updated
        self.assertIn(PropertyId.FLASH, device._updated_properties)

    def test_properties_cascade(self) -> None:
        """Test setting cascade property."""

        # Create dummy device with cascade
        device = AC(0, 0, 0)
        device._capabilities.set(AC.Capability.CASCADE)

        # Enable a cascade mode
        device.cascade_mode = AC.CascadeMode.DOWN

        # Assert state is expected
        self.assertEqual(device.cascade_mode, AC.CascadeMode.DOWN)

        # Assert correct property is being updated
        self.assertIn(PropertyId.CASCADE, device._updated_properties)

    def test_properties_out_silent(self) -> None:
        """Test setting out silent property."""

        # Create dummy device with out silent
        device = AC(0, 0, 0)
        device._capabilities.set(AC.Capability.OUT_SILENT)

        # Enable out silent
        device.out_silent = True

        # Assert state is expected
        self.assertEqual(device.out_silent, True)

        # Assert correct property is being updated
        self.assertIn(PropertyId.OUT_SILENT, device._updated_properties)

    def test_properties_sound(self) -> None:
        """Test setting sound property."""

        # Create dummy device with sound
        device = AC(0, 0, 0)
        device._capabilities.set(AC.Capability.SOUND)

        # Enable sound
        device.sound = True

        # Assert state is expected
        self.assertEqual(device.sound, True)

        # Assert correct property is being updated
        self.assertIn(PropertyId.SOUND, device._updated_properties)

    def test_properties_ieco(self) -> None:
        """Test ieco supported and updated properties for all capability combinations."""
        # Cool only
        device = AC(0, 0, 0)
        device._capabilities.set(AC.Capability.IECO_COOL, True)
        device._capabilities.set(AC.Capability.IECO_HEAT, False)
        device._update_supported_properties()
        self.assertIn(PropertyId.IECO, device._supported_properties)

        device.ieco = True
        self.assertIn(PropertyId.IECO, device._updated_properties)

        # Heat only
        device = AC(0, 0, 0)
        device._capabilities.set(AC.Capability.IECO_COOL, False)
        device._capabilities.set(AC.Capability.IECO_HEAT, True)
        device._update_supported_properties()
        self.assertIn(PropertyId.IECO, device._supported_properties)

        device.ieco = True
        self.assertIn(PropertyId.IECO, device._updated_properties)

        # Both
        device = AC(0, 0, 0)
        device._capabilities.set(AC.Capability.IECO_COOL, True)
        device._capabilities.set(AC.Capability.IECO_HEAT, True)
        device._update_supported_properties()
        self.assertIn(PropertyId.IECO, device._supported_properties)

        device.ieco = True
        self.assertIn(PropertyId.IECO, device._updated_properties)

        # Neither
        device = AC(0, 0, 0)
        device._capabilities.set(AC.Capability.IECO_COOL, False)
        device._capabilities.set(AC.Capability.IECO_HEAT, False)
        device._update_supported_properties()
        self.assertNotIn(PropertyId.IECO, device._supported_properties)

    async def test_apply_properties_beep(self) -> None:
        """Test that apply() always sends the beep property"""

        # Create dummy device
        device = AC(0, 0, 0)

        # Enable an unrelated property
        device._supported_properties.add(PropertyId.IECO)
        device.ieco = True

        # Patch to prevent network access and catch SetPropertiesCommand construction
        with (
            patch(
                "msmart.device.AC.device.AirConditioner._send_commands_get_responses", return_value=[]),
            patch("msmart.device.AC.device.SetPropertiesCommand", autospec=True) as patched_class
        ):

            # Apply changed settings
            await device.apply()

            # Assert patched method was awaited
            patched_class.assert_called_once()

            # Get call arguments
            args, _kwargs = patched_class.call_args
            props = args[0]

            # Assert buzzer present
            self.assertIn(PropertyId.BUZZER, props)


class TestRefresh(unittest.IsolatedAsyncioTestCase):

    async def test_refresh_get_state(self) -> None:
        """Test that refresh() sends the GetStateCommand."""

        # Create dummy device
        device = AC(0, 0, 0)

        # Patch _send_commands_get_responses so we can inspect the commands sent
        with patch("msmart.device.AC.device.AirConditioner._send_commands_get_responses", return_value=[]) as patched_method:
            await device.refresh()

            # Assert patched method was awaited
            patched_method.assert_awaited_once()

            # Get call arguments
            args, kwargs = patched_method.call_args
            commands = args[0]

            self.assertTrue(any(isinstance(cmd, GetStateCommand)
                            for cmd in commands))

    async def test_refresh_group4_energy_usage(self) -> None:
        """Test that refresh() sends GetGroupDataCommand(4) when energy usage is enabled."""

        # Create dummy device
        device = AC(0, 0, 0)
        device.enable_energy_usage_requests = True

        # Patch _send_commands_get_responses so we can inspect the commands sent
        with patch("msmart.device.AC.device.AirConditioner._send_commands_get_responses", return_value=[]) as patched_method:
            await device.refresh()

            # Assert patched method was awaited
            patched_method.assert_awaited_once()

            # Get call arguments
            args, kwargs = patched_method.call_args
            commands = args[0]

            self.assertTrue(any(isinstance(cmd, GetGroupDataCommand) and cmd._group == 4
                            for cmd in commands))

    async def test_refresh_group5_humidity(self) -> None:
        """Test that refresh() sends GetGroupDataCommand(5) when humidity is supported."""

        # Create dummy device
        device = AC(0, 0, 0)
        device._capabilities.set(AC.Capability.HUMIDITY)

        # Patch _send_commands_get_responses so we can inspect the commands sent
        with patch("msmart.device.AC.device.AirConditioner._send_commands_get_responses", return_value=[]) as patched_method:
            await device.refresh()

            # Assert patched method was awaited
            patched_method.assert_awaited_once()

            # Get call arguments
            args, kwargs = patched_method.call_args
            commands = args[0]

            self.assertTrue(any(isinstance(cmd, GetGroupDataCommand) and cmd._group == 5
                            for cmd in commands))

    async def test_refresh_group5_enabled(self) -> None:
        """Test that refresh() sends GetGroupDataCommand(5) when enabled."""

        # Create dummy device
        device = AC(0, 0, 0)
        device.enable_group5_data_requests = True

        # Patch _send_commands_get_responses so we can inspect the commands sent
        with patch("msmart.device.AC.device.AirConditioner._send_commands_get_responses", return_value=[]) as patched_method:
            await device.refresh()

            # Assert patched method was awaited
            patched_method.assert_awaited_once()

            # Get call arguments
            args, kwargs = patched_method.call_args
            commands = args[0]

            self.assertTrue(any(isinstance(cmd, GetGroupDataCommand) and cmd._group == 5
                            for cmd in commands))

    async def test_refresh_group1_enabled(self) -> None:
        """Test that refresh() sends GetGroupDataCommand(1) when enabled."""

        device = AC(0, 0, 0)
        device.enable_group1_data_requests = True

        with patch("msmart.device.AC.device.AirConditioner._send_commands_get_responses", return_value=[]) as patched_method:
            await device.refresh()
            patched_method.assert_awaited_once()

            args, _ = patched_method.call_args
            commands = args[0]

            self.assertTrue(any(isinstance(cmd, GetGroupDataCommand) and cmd._group == 1
                            for cmd in commands))

    async def test_refresh_group2_enabled(self) -> None:
        """Test that refresh() sends GetGroupDataCommand(2) when enabled."""

        device = AC(0, 0, 0)
        device.enable_group2_data_requests = True

        with patch("msmart.device.AC.device.AirConditioner._send_commands_get_responses", return_value=[]) as patched_method:
            await device.refresh()
            patched_method.assert_awaited_once()

            args, _ = patched_method.call_args
            commands = args[0]

            self.assertTrue(any(isinstance(cmd, GetGroupDataCommand) and cmd._group == 2
                            for cmd in commands))

    async def test_refresh_group7_enabled(self) -> None:
        """Test that refresh() sends GetGroupDataCommand(7) when enabled."""

        device = AC(0, 0, 0)
        device.enable_group7_data_requests = True

        with patch("msmart.device.AC.device.AirConditioner._send_commands_get_responses", return_value=[]) as patched_method:
            await device.refresh()
            patched_method.assert_awaited_once()

            args, _ = patched_method.call_args
            commands = args[0]

            self.assertTrue(any(isinstance(cmd, GetGroupDataCommand) and cmd._group == 7
                            for cmd in commands))

    async def test_refresh_group_disabled_by_default(self) -> None:
        """Test that Groups 1, 2 and 7 are NOT requested by default."""

        device = AC(0, 0, 0)

        with patch("msmart.device.AC.device.AirConditioner._send_commands_get_responses", return_value=[]) as patched_method:
            await device.refresh()
            patched_method.assert_awaited_once()

            args, _ = patched_method.call_args
            commands = args[0]

            for group in [1, 2, 7]:
                self.assertFalse(any(isinstance(cmd, GetGroupDataCommand) and cmd._group == group
                                 for cmd in commands),
                                 msg=f"GetGroupDataCommand({group}) should not be sent by default")

    async def test_refresh_properties(self) -> None:
        """Test that refresh() sends the GetPropertiesCommand when supported properties are present."""

        # Create dummy device
        device = AC(0, 0, 0)
        device._supported_properties.add(PropertyId.BREEZE_CONTROL)

        # Patch _send_commands_get_responses so we can inspect the commands sent
        with patch("msmart.device.AC.device.AirConditioner._send_commands_get_responses", return_value=[]) as patched_method:
            await device.refresh()

            # Assert patched method was awaited
            patched_method.assert_awaited_once()

            # Get call arguments
            args, kwargs = patched_method.call_args
            commands = args[0]

            self.assertTrue(any(isinstance(cmd, GetPropertiesCommand)
                            for cmd in commands))


class TestApplyTimers(unittest.IsolatedAsyncioTestCase):
    # pylint: disable=protected-access

    async def test_timer_valid_only_when_changed(self) -> None:
        """Test that only a timer change marks the timers valid."""
        device = AC(0, 0, 0)
        with patch.object(device, "_send_commands_get_responses", return_value=[]) as send:
            # Set, unrelated change, clear, unrelated change
            for name, value, expected in (
                    ("off_timer", 60, True), ("target_temperature", 22, False),
                    ("off_timer", 0, True), ("target_temperature", 23, False)):
                setattr(device, name, value)
                await device.apply()
                cmd = send.call_args.args[0]
                self.assertEqual(cmd.timer_valid, expected, msg=name)

    async def test_timer_set_during_apply(self) -> None:
        """Test that a timer set while a command is in flight is still sent."""
        device = AC(0, 0, 0)
        sent = []

        async def send(cmd) -> list:
            sent.append((cmd.on_timer, cmd.off_timer, cmd.timer_valid))
            if len(sent) == 1:
                device.off_timer = 30
            return []

        device.on_timer = 90
        with patch.object(device, "_send_commands_get_responses", send):
            await device.apply()
            await device.apply()

        self.assertEqual(sent, [(90, 0, True), (90, 30, True)])


class TestSendCommandGetResponse(unittest.IsolatedAsyncioTestCase):
    # pylint: disable=protected-access

    async def test_refresh_no_response(self) -> None:
        """Test that a refresh() with no response marks a device as offline."""

        # Create a dummy device
        device = AC(0, 0, 0)

        # Force device online
        device._online = True
        self.assertEqual(device.online, True)

        # Patch _send_command to return no responses
        with patch("msmart.base_device.Device._send_command", return_value=[]) as patched_method:

            # Refresh device
            await device.refresh()

            # Assert patched method was awaited
            patched_method.assert_awaited()

        # Assert device is now offline
        self.assertEqual(device.online, False)

    async def test_refresh_valid_response(self) -> None:
        """Test that a refresh() with any valid response marks a device as online and supported."""
        TEST_RESPONSE = bytes.fromhex(
            "aa23ac00000000000303c00145660000003c0010045c6b20000000000000000000020d79")

        # Create a dummy device
        device = AC(0, 0, 0)

        # Assert device starts offline and unsupported
        self.assertEqual(device.online, False)
        self.assertEqual(device.supported, False)

        # Patch _send_command to return a valid state response
        with patch("msmart.base_device.Device._send_command", return_value=[TEST_RESPONSE]) as patched_method:

            # Refresh device
            await device.refresh()

            # Assert patched method was awaited
            patched_method.assert_awaited()

        # Assert device is now online and supported
        self.assertEqual(device.online, True)
        self.assertEqual(device.supported, True)

    async def test_refresh_one_response(self) -> None:
        """Test that a refresh() with only one response stays online."""
        TEST_RESPONSE = bytes.fromhex(
            "aa23ac00000000000303c00145660000003c0010045c6b20000000000000000000020d79")

        # Create a dummy device
        device = AC(0, 0, 0)

        # Force device online
        device._online = True
        self.assertEqual(device.online, True)

        # Dummy method to only respond to state commands
        packet_count = 0

        async def _get_responses_sometimes(self, command) -> list[bytes]:
            nonlocal packet_count

            packet_count += 1
            if isinstance(command, GetStateCommand):
                return [TEST_RESPONSE]
            else:
                return []

        # Patch _send_command to return test responses
        with patch("msmart.base_device.Device._send_command", new=_get_responses_sometimes):

            # Force additional features so refresh() sends multiple requests are sent
            device.enable_energy_usage_requests = True
            device._capabilities.set(AC.Capability.HUMIDITY)

            # Refresh device
            await device.refresh()

        # Assert expected number of packets was sent
        self.assertEqual(packet_count, 3)

        # Assert device is still online
        self.assertEqual(device.online, True)
        self.assertEqual(device.supported, True)

    async def test_refresh_supported_sticky(self) -> None:
        """Test that once set, the supported property remains true if the device doesn't respond."""
        TEST_RESPONSE = bytes.fromhex(
            "aa23ac00000000000303c00145660000003c0010045c6b20000000000000000000020d79")

        # Create a dummy device
        device = AC(0, 0, 0)

        # Assert device starts offline and unsupported
        self.assertEqual(device.online, False)
        self.assertEqual(device.supported, False)

        # Patch _send_command to return response
        with patch("msmart.base_device.Device._send_command", return_value=[TEST_RESPONSE]) as patched_method:

            # Refresh device
            await device.refresh()

            # Assert patched method was awaited
            patched_method.assert_awaited()

        # Assert device is online and supported
        self.assertEqual(device.online, True)
        self.assertEqual(device.supported, True)

        # Patch _send_command to return no response
        with patch("msmart.base_device.Device._send_command", return_value=[]) as patched_method:

            # Refresh device again
            await device.refresh()

            # Assert patched method was awaited
            patched_method.assert_awaited()

        # Assert device is now offline and but still supported
        self.assertEqual(device.online, False)
        self.assertEqual(device.supported, True)

    async def test_refresh_incorrect_device_type_response(self) -> None:
        """Test that a refresh() with a response from the wrong device type marks a device as online but unsupported."""
        # https://github.com/mill1000/midea-ac-py/issues/374#issuecomment-3240831784
        TEST_RESPONSE = bytes.fromhex(
            "aa63cc0000000000000301fe00000043005000728c8000bc00728c728c808000010141ff010203000603010000000000000001000103010000000000000000000001000100010000000000000000000000000001000200000100000101000102ff02ffa2")

        # Create a dummy device
        device = AC(0, 0, 0)

        # Assert device starts offline and unsupported
        self.assertEqual(device.online, False)
        self.assertEqual(device.supported, False)

        # Patch _send_command to return response
        with patch("msmart.base_device.Device._send_command", return_value=[TEST_RESPONSE]) as patched_method:

            with self.assertLogs("msmart", logging.ERROR) as log:
                # Refresh device
                await device.refresh()

                # Check for error message
                self.assertRegex("\n".join(log.output),
                                 "Received device type.*expected device type 0xAC")

            # Assert patch method was awaited
            patched_method.assert_awaited()

            # Assert device is online but unsupported
            self.assertEqual(device.online, True)
            self.assertEqual(device.supported, False)

    async def test_get_capabilities_bad_response(self):
        """Test that get_capabilities() with any unexpected response outputs an error."""
        # "Notify" response with the same ID as capabilities response
        # https://github.com/mill1000/midea-msmart/issues/122#issue-2281252018
        TEST_RESPONSE = bytes.fromhex(
            "aa1aac00000000000205b50310060101090001010a000101dcbcb4")

        # Create a dummy device
        device = AC(0, 0, 0)

        # Patch _send_command to return test response
        with patch("msmart.base_device.Device._send_command", return_value=[TEST_RESPONSE]) as patched_method:
            # Get device capabilities
            with self.assertLogs("msmart", logging.DEBUG) as log:
                await device.get_capabilities()

                self.assertRegex("\n".join(log.output),
                                 "Failed to query capabilities from device.*")

                self.assertRegex("\n".join(log.output),
                                 "Ignored response of type.*from device.*")

            # Assert patch method was awaited
            patched_method.assert_awaited()


class TestSetFollowMeTemperature(unittest.IsolatedAsyncioTestCase):
    """Test sending an external follow me temperature."""

    async def test_follow_me_enabled(self) -> None:
        """Test when the device accepts the command and reports follow me is enabled."""
        TEST_RESPONSE = bytes.fromhex(
            "aa23ac00000000000303c00145660000003c0010045c6b20000000000000000000020d79")

        # Create a dummy device with follow me disabled
        device = AC(0, 0, 0)
        self.assertFalse(device.follow_me)

        # Create state response and force follow me on
        resp = Response.construct(TEST_RESPONSE)
        self.assertEqual(type(resp), StateResponse)
        resp.follow_me = True

        with patch("msmart.device.AC.device.AirConditioner._send_commands_get_responses", return_value=[resp]) as patched_method:
            await device.send_follow_me_temperature(21.0)

            patched_method.assert_awaited_once()

        # Assert state was updated from the response
        self.assertTrue(device.follow_me)

    async def test_follow_me_not_enabled(self) -> None:
        """Test a warning is logged when the device does not enable follow me."""
        TEST_RESPONSE = bytes.fromhex(
            "aa23ac00000000000303c00145660000003c0010045c6b20000000000000000000020d79")

        # Create a dummy device
        device = AC(0, 0, 0)

        # Create state response and force follow me off
        resp = Response.construct(TEST_RESPONSE)
        self.assertEqual(type(resp), StateResponse)
        resp.follow_me = False

        with (
            self.assertLogs("msmart", logging.WARNING) as log,
            patch("msmart.device.AC.device.AirConditioner._send_commands_get_responses",
                  return_value=[resp]),
        ):
            await device.send_follow_me_temperature(21.0)

            self.assertRegex(
                "\n".join(log.output), "follow me is not enabled.")

        self.assertFalse(device.follow_me)

    async def test_no_response(self) -> None:
        """Test a warning is logged when the device does not respond."""

        # Create a dummy device
        device = AC(0, 0, 0)

        with (
            self.assertLogs("msmart", logging.WARNING) as log,
            patch(
                "msmart.device.AC.device.AirConditioner._send_commands_get_responses", return_value=[])
        ):
            await device.send_follow_me_temperature(21.0)

            # Expect failure
            self.assertRegex(
                "\n".join(log.output), "did not respond to follow me temperature command.")

    async def test_wrong_response(self) -> None:
        """Test a warning is logged when the device responds with an unexpected response."""

        # Create a dummy device
        device = AC(0, 0, 0)

        # Create fake response with the wrong class
        resp = MagicMock(spec=PropertiesResponse)
        resp.follow_me = False

        with (
            self.assertLogs("msmart", logging.WARNING) as log,
            patch(
                "msmart.device.AC.device.AirConditioner._send_commands_get_responses", return_value=[])
        ):
            await device.send_follow_me_temperature(21.0)

            # Expect failure
            self.assertRegex(
                "\n".join(log.output), "did not respond to follow me temperature command.")


class TestDeprecation(unittest.TestCase):
    """Test deprecation of device properties."""

    def test_deprecated_energy_properties(self) -> None:
        """Test accessing deprecated energy properties emits a warning."""

        # Create dummy device
        device = AC(0, 0, 0)

        with self.assertLogs("msmart", logging.DEBUG) as log:
            total_energy = device.total_energy_usage
            current_energy = device.current_energy_usage
            power = device.real_time_power_usage

            self.assertRegex("\n".join(log.output),
                             "'total_energy_usage' is deprecated")
            self.assertRegex("\n".join(log.output),
                             "'current_energy_usage' is deprecated")
            self.assertRegex("\n".join(log.output),
                             "'real_time_power_usage' is deprecated")

    def test_deprecated_use_alternate_energy_format(self) -> None:
        """Test setting alternate energy format property emits a warning."""

        # Create dummy device
        device = AC(0, 0, 0)

        with self.assertLogs("msmart", logging.DEBUG) as log:
            device.use_alternate_energy_format = True

            self.assertRegex("\n".join(log.output),
                             "'use_alternate_energy_format' is deprecated.")

    def test_deprecated_flash_cool(self) -> None:
        """Test accessing deprecated flash_cool properties emits a warning."""

        # Create dummy device
        device = AC(0, 0, 0)

        with self.assertLogs("msmart", logging.DEBUG) as log:
            supports_flash_cool = device.supports_flash_cool

            self.assertRegex("\n".join(log.output),
                             "'supports_flash_cool' is deprecated")

        # Getter
        with self.assertLogs("msmart", logging.DEBUG) as log:
            flash_cool = device.flash_cool

            self.assertRegex("\n".join(log.output),
                             "'flash_cool' is deprecated")

        # Setter
        with self.assertLogs("msmart", logging.DEBUG) as log:
            device.flash_cool = False

            self.assertRegex("\n".join(log.output),
                             "'flash_cool' is deprecated")

    def test_deprecated_beep(self) -> None:
        """Test accessing deprecated beep properties emits a warning."""

        # Create dummy device
        device = AC(0, 0, 0)

        # Getter
        with self.assertLogs("msmart", logging.DEBUG) as log:
            beep = device.beep

            self.assertRegex("\n".join(log.output),
                             "'beep' is deprecated")

        # Setter
        with self.assertLogs("msmart", logging.DEBUG) as log:
            device.beep = False

            self.assertRegex("\n".join(log.output),
                             "'beep' is deprecated")


class TestCapabilityOverrides(unittest.TestCase):
    """Test overriding device capabilities via serialized dict."""
    # pylint: disable=protected-access

    def test_target_temperatures(self) -> None:
        """Test min/max target temperature overrides are applied."""

        # Create dummy device
        device = AC(0, 0, 0)

        device.override_capabilities({"min_target_temperature": 22.5})
        self.assertEqual(device.min_target_temperature, 22.5)

        device.override_capabilities({"max_target_temperature": 40})
        self.assertEqual(device.max_target_temperature, 40.0)

    def test_operational_modes(self) -> None:
        """Test overriding operational modes."""
        TEST_OVERRIDE = {
            "supported_modes": ["HEAT", "COOL", "AUTO"]
        }

        EXPECTED_VALUE = [
            AC.OperationalMode.HEAT,
            AC.OperationalMode.COOL,
            AC.OperationalMode.AUTO,
        ]

        # Create dummy device
        device = AC(0, 0, 0)

        self.assertNotEqual(device.supported_operation_modes, EXPECTED_VALUE)

        device.override_capabilities(TEST_OVERRIDE)

        self.assertEqual(device.supported_operation_modes, EXPECTED_VALUE)

    def test_swing_modes(self) -> None:
        """Test overriding swing modes."""
        TEST_OVERRIDE = {
            "supported_swing_modes": ["BOTH", "HORIZONTAL"]
        }
        EXPECTED_VALUE = [
            AC.SwingMode.BOTH,
            AC.SwingMode.HORIZONTAL,
        ]

        # Create dummy device
        device = AC(0, 0, 0)

        self.assertNotEqual(device.supported_swing_modes, EXPECTED_VALUE)

        device.override_capabilities(TEST_OVERRIDE)

        self.assertEqual(device.supported_swing_modes, EXPECTED_VALUE)

    def test_fan_speeds(self) -> None:
        """Test overriding fan speeds."""
        TEST_OVERRIDE = {
            "supported_fan_speeds": ["AUTO", "HIGH"]
        }
        EXPECTED_VALUE = [
            AC.FanSpeed.AUTO,
            AC.FanSpeed.HIGH,
        ]

        # Create dummy device
        device = AC(0, 0, 0)

        self.assertNotEqual(device.supported_fan_speeds, EXPECTED_VALUE)

        device.override_capabilities(TEST_OVERRIDE)

        self.assertEqual(device.supported_fan_speeds, EXPECTED_VALUE)

    def test_aux_modes(self) -> None:
        """Test overriding aux heat modes."""
        TEST_OVERRIDE = {
            "supported_aux_modes": ["OFF", "AUX_ONLY"]
        }
        EXPECTED_VALUE = [
            AC.AuxHeatMode.OFF,
            AC.AuxHeatMode.AUX_ONLY,
        ]

        # Create dummy device
        device = AC(0, 0, 0)

        self.assertNotEqual(device.supported_aux_modes, EXPECTED_VALUE)

        device.override_capabilities(TEST_OVERRIDE)

        self.assertEqual(device.supported_aux_modes, EXPECTED_VALUE)

    def test_rate_selects(self) -> None:
        """Test overriding rate selects."""
        TEST_OVERRIDE = {
            "supported_rate_selects": ["OFF", "LEVEL_5"]
        }
        EXPECTED_VALUE = [
            AC.RateSelect.OFF,
            AC.RateSelect.LEVEL_5,
        ]

        # Create dummy device
        device = AC(0, 0, 0)

        self.assertNotEqual(device.supported_rate_selects, EXPECTED_VALUE)

        device.override_capabilities(TEST_OVERRIDE)

        self.assertEqual(device.supported_rate_selects, EXPECTED_VALUE)

        # Rate selects is unique in that it is property based
        self.assertIn(PropertyId.RATE_SELECT, device._supported_properties)

    def test_additional_capabilities(self) -> None:
        """Test overriding additional capabilities."""
        TEST_OVERRIDE = {
            "additional_capabilities": ["CUSTOM_FAN_SPEED", "ECO", "FREEZE_PROTECTION"]
        }

        # Create dummy device
        device = AC(0, 0, 0)

        # Alter default capabilities
        device._capabilities.set(AC.Capability.CUSTOM_FAN_SPEED, False)
        device._capabilities.set(AC.Capability.ECO, False)
        device._capabilities.set(AC.Capability.TURBO_COOL, True)
        device._capabilities.set(AC.Capability.TURBO_HEAT, True)
        device._capabilities.set(AC.Capability.SELF_CLEAN, True)

        # Assert the capabilities match
        self.assertEqual(device.supports_custom_fan_speed, False)
        self.assertEqual(device.supports_eco, False)
        self.assertEqual(device.supports_freeze_protection, True)
        self.assertEqual(device.supports_turbo, True)
        self.assertEqual(device.supports_self_clean, True)

        # Override capabilities
        device.override_capabilities(TEST_OVERRIDE)

        # Assert they match
        self.assertEqual(device.supports_custom_fan_speed, True)
        self.assertEqual(device.supports_eco, True)
        self.assertEqual(device.supports_freeze_protection, True)
        self.assertEqual(device.supports_turbo, False)
        self.assertEqual(device.supports_self_clean, False)

    def test_supported_properties(self) -> None:
        """Test overriding capabilities updated supported properties as needed."""
        TEST_OVERRIDE = {
            "additional_capabilities": ["SWING_VERTICAL_ANGLE", "FLASH"]
        }

        # Create dummy device
        device = AC(0, 0, 0)

        # Process capability responses to add additional capabilities and supported properties
        # https://github.com/mill1000/midea-msmart/issues/150#issuecomment-2276158338
        CAPABILITIES_PAYLOAD_0 = bytes.fromhex(
            "b50a12020101430001011402010115020101160201001a020101100201011f020103250207203c203c203c05400001000100")
        CAPABILITIES_PAYLOAD_1 = bytes.fromhex(
            "b5051e020101130201012202010019020100390001010000")

        with memoryview(CAPABILITIES_PAYLOAD_0) as payload0, memoryview(CAPABILITIES_PAYLOAD_1) as payload1:
            resp0 = CapabilitiesResponse(payload0)
            resp1 = CapabilitiesResponse(payload1)

            resp0.merge(resp1)
            device._update_capabilities(resp0)

        # Assert expected capabilities and supported properties
        self.assertEqual(device.supports_breeze_away, True)
        self.assertEqual(device.supports_breeze_mild, True)
        self.assertEqual(device.supports_breezeless, True)

        self.assertIn(PropertyId.BREEZE_CONTROL, device._supported_properties)

        # Assert overrides aren't already supported
        self.assertEqual(device.supports_vertical_swing_angle, False)
        self.assertEqual(device.supports_flash, False)

        self.assertNotIn(PropertyId.SWING_UD_ANGLE,
                         device._supported_properties)
        self.assertNotIn(PropertyId.FLASH, device._supported_properties)

        # Override capabilities
        device.override_capabilities(TEST_OVERRIDE)

        # Verify overrides are now supported and in supported properties
        self.assertEqual(device.supports_vertical_swing_angle, True)
        self.assertEqual(device.supports_flash, True)

        self.assertIn(PropertyId.SWING_UD_ANGLE, device._supported_properties)
        self.assertIn(PropertyId.FLASH, device._supported_properties)

        # Verify overrides removed the original capabilities
        self.assertEqual(device.supports_breeze_away, False)
        self.assertEqual(device.supports_breeze_mild, False)
        self.assertEqual(device.supports_breezeless, False)

        self.assertNotIn(PropertyId.BREEZE_CONTROL,
                         device._supported_properties)

    def test_merging(self) -> None:
        """Test merging capabilities."""
        TEST_OVERRIDE = {
            "supported_modes": ["HEAT", "COOL", "AUTO"],
            "supported_swing_modes": ["BOTH", "HORIZONTAL"]
        }

        EXPECTED_SWING_MODES = [
            AC.SwingMode.BOTH,
            AC.SwingMode.VERTICAL,
            AC.SwingMode.HORIZONTAL,
        ]

        EXPECTED_OP_MODES = [
            AC.OperationalMode.HEAT,
            AC.OperationalMode.COOL,
            AC.OperationalMode.AUTO,
            AC.OperationalMode.DRY,
        ]

        # Create dummy device
        device = AC(0, 0, 0)

        # Force capabilities
        device._supported_op_modes = [AC.OperationalMode.DRY]
        device._supported_swing_modes = [AC.SwingMode.VERTICAL]

        device.override_capabilities(TEST_OVERRIDE, merge=True)

        # Assert merged capability match expected
        self.assertCountEqual(
            device.supported_swing_modes, EXPECTED_SWING_MODES)
        self.assertCountEqual(
            device.supported_operation_modes, EXPECTED_OP_MODES)


if __name__ == "__main__":
    unittest.main()
