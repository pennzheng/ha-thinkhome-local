"""Offline CMD 0x90 regressions for native light groups and security zones."""
import asyncio
import unittest

import test_thinkhome_p9s as base

from custom_components.thinkhome_p9s.binary_sensor import ThinkHomeSecurityZone
from custom_components.thinkhome_p9s.light import ColorMode, DynamicLightManager


class TestGroupSecurity(unittest.IsolatedAsyncioTestCase):
    def setUp(self):
        # Reuse the in-memory writer without inheriting the original test suite.
        self.h = base.ApplicationHarness()
        self.h.setUp()

    async def test_group_echo_ack_does_not_seed_restore_or_cct(self):
        h = self.h
        for kind, value, payload in (("brightness", 64, "AB40"), ("cct", 4000, "AC0FA0")):
            task = asyncio.create_task(h.client.async_set_dimmer_group(h.tid, 3, kind, value))
            self.assertEqual((await h.sent())[13:], bytes.fromhex("10120000030000" + payload))
            await h.rx("11120000030000" + payload)
            self.assertTrue(await task)
        self.assertFalse(h.client.state.dimmer_groups)
        await h.rx("81120000030000ABFF")
        group, = DynamicLightManager(h.rt, lambda _: None).sync_live_entities()
        self.assertEqual(group.supported_color_modes, {ColorMode.BRIGHTNESS})
        await group.async_turn_on()
        self.assertEqual((await h.sent())[18:].hex(), "0000ab14")

    async def test_group_echo_cannot_overwrite_reported_state(self):
        h = self.h
        await h.rx("21120000030000AB40")
        await h.rx("81120000030000AC0FA0")
        group, = DynamicLightManager(h.rt, lambda _: None).sync_live_entities()
        for payload in ("AB01", "ABFF", "AC1004"):
            await h.rx("11120000030000" + payload)
            self.assertTrue(group.is_on)
            self.assertEqual(group.brightness, 163)
            self.assertEqual(group.color_temp_kelvin, 4000)
        await h.rx("81120000030000ABFF")
        await group.async_turn_on()
        self.assertEqual((await h.sent())[18:].hex(), "0000ab40")

    async def test_group_invalid_cct_preserves_last_valid_mode_and_control(self):
        h = self.h
        await h.rx("81120000030000ABFF")
        group, = DynamicLightManager(h.rt, lambda _: None).sync_live_entities()
        await h.rx("81120000030000AC0000")
        self.assertEqual(group.supported_color_modes, {ColorMode.BRIGHTNESS})
        await h.rx("21120000030000AC0FA0")
        for value in (0, 2699, 6501, 65535):
            await h.rx(f"81120000030000AC{value:04X}")
            self.assertEqual(group.supported_color_modes, {ColorMode.COLOR_TEMP})
            self.assertEqual(group.color_temp_kelvin, 4000)
        await group.async_turn_on(brightness=100, color_temp_kelvin=4100)
        self.assertEqual([frame[18:].hex() for frame in h.tx], ["0000ab27", "0000ac1004"])
        await h.rx("81120000030000AC1004")
        self.assertEqual(group.color_temp_kelvin, 4100)
        h.rt.read_only = True
        with self.assertRaises(h.pkg.HomeAssistantError):
            await group.async_turn_off()
        self.assertEqual(len(h.tx), 2)

    async def test_only_sensitivity_write_is_exposed(self):
        from custom_components.thinkhome_p9s import protocol

        h = self.h
        self.assertNotIn("set_security_arm", h.services)
        self.assertNotIn("set_security_arm:", (base.COMP_DIR / "services.yaml").read_text())
        self.assertFalse(hasattr(h.client, "async_set_security_cfg"))
        self.assertFalse(hasattr(protocol, "build_cmd10_security_cfg"))
        for value in (0, 1):
            await h.service("set_trigger_sensor_cfg", tid=h.tid, route=2, setting="A2", value=value)
            self.assertEqual((await h.sent())[13:].hex(), f"0f31000002000000a2{value:04x}")
        self.assertEqual(len(h.tx), 2)

    async def test_arm_feedback_is_independent_of_transmitter_battery_fault(self):
        h = self.h
        events = await h.event_bus()
        zone = ThinkHomeSecurityZone(h.rt, h.tid, 1)
        for payload, armed, fault in (
            ("2001", None, True), ("0301", True, True), ("2000", True, False),
            ("0300", False, False), ("2001", False, True),
        ):
            await h.rx("81310000010000" + payload)
            self.assertIs(zone.extra_state_attributes["armed"], armed)
            self.assertIs(zone.extra_state_attributes["transmitter_battery_fault"], fault)
            self.assertIsNone(zone.extra_state_attributes["battery_low"])
            self.assertIsNone(zone.is_on)
        self.assertFalse(events or h.tx)

    async def test_invalid_reports_cannot_discover_trigger_or_clear_a_zone(self):
        h = self.h
        events = await h.event_bus()
        invalid = (
            "8131000001000004", "813100000100000401FF", "813100000100000400FF",
            "813100000000000401", "813100004100000401", "813100010100000401",
            "813100000100010401", "8131000001000004FF", "813100000100000002",
            "813100000100000302", "813100000100000503", "813100000100001065",
            "813100000100002002", "813100000100005003", "813100000100005001FF",
        )
        for body in invalid:
            await h.rx(body)
            self.assertFalse(h.client.state.security_zones or events, body)
        await h.rx("813100000100000401")
        zone = ThinkHomeSecurityZone(h.rt, h.tid, 1)
        attrs = zone.extra_state_attributes
        for body in invalid:
            await h.rx(body)
            self.assertTrue(zone.is_on, body)
            self.assertEqual(zone.extra_state_attributes, attrs, body)
        self.assertEqual([data["event"] for _, data in events], ["alarm"])
        await h.rx("813100000100000400")
        self.assertFalse(zone.is_on or h.tx)

    async def test_telemetry_never_changes_zone_event_pair(self):
        h = self.h
        events = await h.event_bus()
        zone = ThinkHomeSecurityZone(h.rt, h.tid, 1)
        await h.rx("813100000100001032")
        self.assertIsNone(zone.is_on)
        self.assertIsNone(zone.extra_state_attributes["event_value"])
        await h.rx("813100000100000502")
        for payload in ("10FE", "6032", "5001", "5002", "10FF"):
            await h.rx("81310000010000" + payload)
            attrs = zone.extra_state_attributes
            self.assertEqual((attrs["event"], attrs["event_value"]), ("open_timeout", 2))
        self.assertTrue(attrs["tamper"])
        self.assertFalse(attrs["battery_low"])
        self.assertEqual(attrs["rssi"], 50)
        self.assertEqual([data["event"] for _, data in events],
                         ["open_timeout", "battery_low", "tamper", "transmitter_restart"])
        self.assertFalse(h.tx)

    async def test_zone_clear_only_resolves_its_own_source(self):
        h = self.h
        events = await h.event_bus()
        zone = ThinkHomeSecurityZone(h.rt, h.tid, 1)
        for payload, active, event, value in (
            ("0502", True, "open_timeout", 2),
            ("0401", True, "alarm", 1),
            ("0400", True, "open_timeout", 2),
            ("0401", True, "alarm", 1),
            ("0500", True, "alarm", 1),
            ("0400", False, None, 0),
            ("0001", True, "triggered", 1),
            ("0400", True, "triggered", 1),
            ("0000", False, None, 0),
            ("0500", False, "closed", 0),
        ):
            await h.rx("81310000010000" + payload)
            attrs = zone.extra_state_attributes
            self.assertEqual((zone.is_on, attrs["event"], attrs["event_value"]),
                             (active, event, value), payload)
        self.assertEqual([data["event"] for _, data in events], ["open_timeout", "alarm", "alarm"])
        self.assertFalse(h.tx)
