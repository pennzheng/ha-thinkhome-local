"""Offline meter and P9C regressions using the in-memory CMD 90 bridge."""

import asyncio
import unittest
from types import SimpleNamespace

import test_thinkhome_p9s as fixtures

from custom_components.thinkhome_p9s.binary_sensor import DynamicReadOnlyTerminalManager
from custom_components.thinkhome_p9s.const import HW_TYPE_P8C, HW_TYPE_P9C, HW_TYPE_P9C_3P
from custom_components.thinkhome_p9s.diagnostics import build_diagnostics_payload
from custom_components.thinkhome_p9s.sensor import DynamicSensorManager
from custom_components.thinkhome_p9s.switch import ThinkHomeRelaySwitch


class TestMeterRegressions(unittest.IsolatedAsyncioTestCase):
    def setUp(self):
        self.case = fixtures.ApplicationHarness()
        self.case.setUp()
        self.rx = self.case.rx
        self.state = self.case.client.state
        self.tid = self.case.tid

    def tearDown(self):
        self.assertFalse(self.case.tx)

    async def test_invalid_relay_frames_neither_restore_nor_confirm_power(self):
        client = self.case.client
        self.state._ensure_discovered(self.tid).hw_type = HW_TYPE_P9C
        relay = ThinkHomeRelaySwitch(self.case.rt, self.tid)
        await self.rx("8111000001000000FF")
        for on, ack in ((False, "11110000010000F000"), (True, "8111000001000000FF")):
            await self.rx("811100000100000100")
            task = asyncio.create_task(client.async_set_switch(self.tid, 1, on))
            await self.case.sent()
            self.assertEqual(self.case.tx.pop()[18:], bytes((0, 0, 0xF0, 0xFF if on else 0)))
            for frame in (
                "811100000100000000FF", "8111000001000001FF", "11110000010000F002",
                "8111000001000002FF", "811100000100000101FF", "8111000101000000FF",
                "811100000100010000", "8111000001000000",
            ):
                with self.subTest(frame=frame, on=on):
                    self.assertFalse(await self.rx(frame))
                    self.assertFalse(relay.available)
                    self.assertIs(relay.is_on, not on)
            await self.rx("811100000100000101")
            self.assertTrue(relay.available)
            await asyncio.sleep(0)
            self.assertFalse(task.done())
            await self.rx(ack)
            self.assertTrue(await task)
            self.assertIs(relay.is_on, on)

    async def test_invalid_decimal_scale_preserves_offline_meter(self):
        await self.rx("813900000103200055F0")
        await self.rx("81390000011000000000")
        meter = self.state.power_meters[self.tid]
        for frame in ("813900000103F00055F0", "813900000103A055F0", "813900100103F00055F000000000"):
            with self.subTest(frame=frame):
                self.assertFalse(await self.rx(frame))
                self.assertEqual(meter.voltage_v, 220)
                self.assertIs(meter.online, False)
        await self.rx("813900000203A00055F0")
        self.assertNotIn((self.tid, 2), self.state.meters_by_route)
        await self.rx("81390000010390989680")
        self.assertEqual(meter.voltage_v, 0.01)
        self.assertTrue(meter.online)
        # Energy uses the whole counter, including its high nibble.
        await self.rx("813900000102F0000000")
        self.assertEqual(meter.energy_raw, 0xF0000000)

    async def test_overlong_work_report_cannot_start_or_rearm_reminder(self):
        events = await self.case.event_bus()
        key = (self.tid, 1)
        await self.rx("81910000010202D001FF")
        self.assertNotIn(key, self.state.work_minutes)
        self.assertFalse(events)
        await self.rx("81910000010202D001")
        await self.rx("81910000010202D000FF")
        self.assertTrue(self.state.work_running[key])
        await self.rx("81910000010202D001")
        self.assertEqual(len(events), 1)
        await self.rx("81910000010202D000")
        await self.rx("81910000010202D001")
        self.assertEqual(len(events), 2)

    async def test_retain_width_and_invalid_echo_preserve_last_good_values(self):
        await self.rx("8139000002E20055F001")
        await self.rx("81390000020200002710")
        await self.rx("1F39000002A1000000C6")
        meter = self.state.meters_by_route[self.tid, 2]
        for body in (
            "8139001002E200000000", "8139000002E200000000FF",
            "81390010020200000000", "8139000002020000271000000000",
            "81390000020200002710FF", "81390011020200000000000000",
            "1F39000102A1000000010011223301", "1F39000102A100000001",
            "1F39000002A10000000100", "1F39000002A1000000",
        ):
            with self.subTest(body=body):
                await self.rx(body)
                self.assertEqual((meter.protection, meter.protection_value_raw), (1, 22000))
                self.assertEqual((meter.energy_raw, meter.energy_kwh), (10000, 100))
                self.assertEqual(meter.lower_limit_raw, 198)
        await self.rx("8139001003E200000000")
        await self.rx("1F39000103A100000001")
        self.assertNotIn((self.tid, 3), self.state.meters_by_route)

    async def test_compact_extended_and_legacy_readings(self):
        await self.rx("8139000001032055F0")
        meter = self.state.power_meters[self.tid]
        self.assertEqual(meter.voltage_v, 220)
        for attr in ("10000000", "21000001", "22000000"):
            await self.rx("8139000001" + attr)
        self.assertEqual((meter.online, meter.valve_open, meter.leak), (False, True, False))
        await self.rx("81390010010321005DC000000000")
        self.assertEqual(meter.voltage_l1_v, 240)
        self.assertTrue(meter.online)
        for retain, raw, divisor in (
            ("0000", "00002710", 100), ("0001", "00002710", 1000),
            ("0010", "0000000100002710", 100), ("0011", "0000000100002710", 1000),
        ):
            with self.subTest(retain=retain):
                await self.rx(f"8139{retain}0102{raw}")
                self.assertEqual(meter.energy_raw, int(raw, 16))
                self.assertAlmostEqual(meter.energy_kwh, int(raw, 16) / divisor)
        await self.rx("8139001001E20055F00200000000")
        self.assertEqual((meter.protection, meter.protection_value_raw), (2, 22000))

    async def test_route_offline_and_recovery(self):
        for route in ("01", "02"):
            for attr in ("03200055F0", "0200002710", "E100000001", "E200000000", "E300000002"):
                await self.rx("81390000" + route + attr)
        await self.rx("8139000002E000000001")
        await self.rx("819100000202000101")
        sensors = {e._spec.key: e for e in DynamicSensorManager(self.case.rt, lambda _: None).sync_live_entities()}
        flags = DynamicReadOnlyTerminalManager(self.case.rt, lambda _: None).sync_live_entities()
        affected = [sensors[k] for k in ("voltage_2", "energy_2", "energy_raw_2")]
        affected += [e for e in flags if e._key[1] == 2 and e._field != "comm_fault"]
        fault, = [e for e in flags if e._field == "comm_fault"]
        self.assertEqual(len(affected), 6)
        self.assertTrue(all(e.available for e in affected))
        await self.rx("81390000021000000000")
        for body in ("8139000002E000000001", "1F39000002A1000000C6", "813900000210000000FF",
                     "813900100203200055F0", "81390000010320005DC0"):
            await self.rx(body)
            self.assertTrue(all(not e.available for e in affected), body)
        self.assertTrue(fault.available and fault.is_on)
        self.assertTrue(sensors["voltage"].available and sensors["work_time_2"].available)
        self.assertTrue(all(e.available for e in flags if e._key[1] == 1))
        self.assertEqual(sensors["voltage_2"].native_value, 220)
        diag = build_diagnostics_payload(self.case.rt, SimpleNamespace(entry_id="entry", options={}))
        self.assertIs(next(m for m in diag["power_meters"] if m["route"] == 2)["online"], False)
        for body in ("81390000021000000001", "81390000020320005DC0"):
            await self.rx("81390000021000000000")
            await self.rx(body)
            self.assertTrue(all(e.available for e in affected))
            self.assertIs(self.state.meters_by_route[self.tid, 2].online_flag, True)
        self.assertEqual(sensors["voltage_2"].native_value, 240)
        self.case.client.state.connected = False
        self.assertFalse(fault.available or any(e.available for e in affected))

    async def test_only_same_breaker_route_off_rearms_work_reminder(self):
        events = await self.case.event_bus()
        for tid, hw in ((self.tid, HW_TYPE_P9C), (self.case.other, HW_TYPE_P8C)):
            await self.rx("8111000001000000FF", tid)
            self.state.discovered_terminals[tid].hw_type = hw
            await self.rx("81910000010202D001", tid)
        await self.rx("81910000020202D001")
        sensor = next(e for e in DynamicSensorManager(self.case.rt, lambda _: None).sync_live_entities()
                      if e._tid == self.tid and e._spec.key == "work_time")
        await self.rx("811100000100000000", self.case.other)
        await self.rx("811100000100000100")  # relay offline, not switched off
        await self.rx("811100000100000000FF")  # malformed OFF
        await self.rx("8111000001000000FF")
        await self.rx("81910000010202D001")
        self.assertTrue(sensor.extra_state_attributes["still_running"])
        self.assertEqual(len(events), 3)
        for hw, off in ((HW_TYPE_P9C, "811100000100000000"), (HW_TYPE_P9C_3P, "11110000010000F000")):
            self.state.discovered_terminals[self.tid].hw_type = hw
            await self.rx(off)
            self.assertFalse(sensor.extra_state_attributes["still_running"])
            self.assertEqual(sensor.native_value, 720)
            self.assertTrue(self.state.work_running[self.tid, 2])
            self.assertTrue(self.state.work_running[self.case.other, 1])
            await self.rx("8111000001000000FF")
            await self.rx("81910000010202D001")
            await self.rx("81910000010202D001")
        self.assertEqual([(d["terminal_id"], d["route"]) for _, d in events[3:]], [(self.tid, 1)] * 2)
