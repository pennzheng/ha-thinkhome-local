"""Automated unit & offline E2E test suite for ThinkHome P9S Local (v0.7.3).

Runs with pure Python standard library (unittest) — no Home Assistant installation
and no TCP port binding required (uses socket.socketpair for sandbox-friendly E2E).
All gateway IDs, terminal IDs, MACs, and IPs in this test suite are synthetic fixtures.
"""
from __future__ import annotations

import ast
import asyncio
from enum import Enum
import importlib
from pathlib import Path
import socket
import struct
import sys
import types
import unittest

REPO_ROOT = Path(__file__).resolve().parents[1]
COMP_DIR = REPO_ROOT / "custom_components" / "thinkhome_p9s"

sys.path.insert(0, str(REPO_ROOT))


def _install_ha_stubs() -> None:
    """Install minimal Home Assistant stub modules for offline test execution."""
    if "homeassistant" in sys.modules:
        return

    def mkmod(name: str) -> types.ModuleType:
        m = types.ModuleType(name)
        sys.modules[name] = m
        return m

    mkmod("homeassistant")
    ha_const = mkmod("homeassistant.const")
    ha_const.ATTR_TEMPERATURE = "temperature"
    ha_const.CONF_HOST = "host"
    ha_const.CONF_PORT = "port"
    ha_const.EVENT_HOMEASSISTANT_STOP = "homeassistant_stop"
    ha_const.LIGHT_LUX = "lx"
    ha_const.PERCENTAGE = "%"

    class _Unit(str, Enum):
        CELSIUS = "°C"
        VOLT = "V"
        AMPERE = "A"
        WATT = "W"

    ha_const.UnitOfTemperature = _Unit
    ha_const.UnitOfElectricPotential = _Unit
    ha_const.UnitOfElectricCurrent = _Unit
    ha_const.UnitOfPower = _Unit

    ha_exc = mkmod("homeassistant.exceptions")

    class HomeAssistantError(Exception):
        pass

    ha_exc.HomeAssistantError = HomeAssistantError

    ha_core = mkmod("homeassistant.core")
    ha_core.HomeAssistant = object
    ha_core.Event = object
    ha_core.callback = lambda fn: fn

    ha_ce = mkmod("homeassistant.config_entries")
    ha_ce.ConfigEntry = object
    ha_ce.ConfigFlowResult = dict

    class ConfigFlow:
        def __init_subclass__(cls, **kwargs):
            pass

        async def async_set_unique_id(self, unique_id: str) -> None:
            self._unique_id = unique_id

        def _abort_if_unique_id_configured(self, updates=None) -> None:
            self._updates = updates

        def async_show_menu(self, *, step_id: str, menu_options: list[str]) -> dict:
            return {"type": "menu", "step_id": step_id, "menu_options": menu_options}

        def async_show_form(self, *, step_id: str, data_schema=None, errors=None) -> dict:
            return {"type": "form", "step_id": step_id, "errors": errors or {}}

        def async_create_entry(
            self, *, title: str, data: dict, options: dict | None = None
        ) -> dict:
            return {"type": "create_entry", "title": title, "data": data, "options": options or {}}

        def async_abort(self, *, reason: str) -> dict:
            return {"type": "abort", "reason": reason}

    class OptionsFlow:
        def async_show_form(self, *, step_id: str, data_schema=None, errors=None) -> dict:
            return {"type": "form", "step_id": step_id, "errors": errors or {}}

        def async_create_entry(self, *, title: str, data: dict) -> dict:
            return {"type": "create_entry", "title": title, "data": data}

    ha_ce.ConfigFlow = ConfigFlow
    ha_ce.OptionsFlow = OptionsFlow

    mkmod("homeassistant.helpers")
    ha_dr = mkmod("homeassistant.helpers.device_registry")
    ha_dr.DeviceInfo = dict

    ha_er = mkmod("homeassistant.helpers.entity_registry")
    ha_er.async_get = lambda hass: None
    ha_er.async_entries_for_config_entry = lambda reg, entry_id: []

    ha_ent = mkmod("homeassistant.helpers.entity")

    class EntityCategory(str, Enum):
        CONFIG = "config"
        DIAGNOSTIC = "diagnostic"

    class Entity:
        @property
        def entity_category(self):
            return getattr(self, "_attr_entity_category", None)

        async def async_added_to_hass(self) -> None:
            pass

        def async_write_ha_state(self) -> None:
            pass

    ha_ent.EntityCategory = EntityCategory
    ha_ent.Entity = Entity

    ha_ep = mkmod("homeassistant.helpers.entity_platform")
    ha_ep.AddEntitiesCallback = object

    ha_rs = mkmod("homeassistant.helpers.restore_state")

    class RestoreEntity(Entity):
        async def async_get_last_state(self):
            return None

    ha_rs.RestoreEntity = RestoreEntity

    mkmod("homeassistant.components")
    ha_light = mkmod("homeassistant.components.light")
    ha_light.ATTR_BRIGHTNESS = "brightness"
    ha_light.ATTR_COLOR_TEMP_KELVIN = "color_temp_kelvin"
    ha_light.ATTR_RGB_COLOR = "rgb_color"

    class ColorMode(str, Enum):
        ONOFF = "onoff"
        BRIGHTNESS = "brightness"
        COLOR_TEMP = "color_temp"
        RGB = "rgb"

    class LightEntity(Entity):
        pass

    ha_light.ColorMode = ColorMode
    ha_light.LightEntity = LightEntity

    ha_sw = mkmod("homeassistant.components.switch")

    class SwitchEntity(Entity):
        pass

    ha_sw.SwitchEntity = SwitchEntity

    ha_bs = mkmod("homeassistant.components.binary_sensor")

    class BinarySensorDeviceClass(str, Enum):
        CONNECTIVITY = "connectivity"
        SAFETY = "safety"
        MOTION = "motion"

    class BinarySensorEntity(Entity):
        pass

    ha_bs.BinarySensorDeviceClass = BinarySensorDeviceClass
    ha_bs.BinarySensorEntity = BinarySensorEntity

    ha_sens = mkmod("homeassistant.components.sensor")

    class SensorDeviceClass(str, Enum):
        TEMPERATURE = "temperature"
        HUMIDITY = "humidity"
        ILLUMINANCE = "illuminance"
        VOLTAGE = "voltage"
        CURRENT = "current"
        POWER = "power"
        POWER_FACTOR = "power_factor"
        FREQUENCY = "frequency"
        PM25 = "pm25"
        PM10 = "pm10"
        CO2 = "carbon_dioxide"
        SOUND_PRESSURE = "sound_pressure"

    class SensorStateClass(str, Enum):
        MEASUREMENT = "measurement"
        TOTAL_INCREASING = "total_increasing"

    class SensorEntity(Entity):
        pass

    ha_sens.SensorDeviceClass = SensorDeviceClass
    ha_sens.SensorStateClass = SensorStateClass
    ha_sens.SensorEntity = SensorEntity

    ha_clim = mkmod("homeassistant.components.climate")

    class ClimateEntityFeature(int):
        TARGET_TEMPERATURE = 1
        FAN_MODE = 8
        SWING_MODE = 32
        TURN_OFF = 128
        TURN_ON = 256

    class HVACMode(str, Enum):
        OFF = "off"
        HEAT = "heat"
        COOL = "cool"
        FAN_ONLY = "fan_only"
        AUTO = "auto"
        DRY = "dry"

    class ClimateEntity(Entity):
        @property
        def native_temperature_unit(self):
            return self._attr_native_temperature_unit

    ha_clim.ClimateEntityFeature = ClimateEntityFeature
    ha_clim.HVACMode = HVACMode
    ha_clim.ClimateEntity = ClimateEntity

    ha_cov = mkmod("homeassistant.components.cover")
    ha_cov.ATTR_POSITION = "position"
    ha_cov.ATTR_TILT_POSITION = "tilt_position"

    class CoverDeviceClass(str, Enum):
        CURTAIN = "curtain"

    class CoverEntityFeature(int):
        OPEN = 1
        CLOSE = 2
        SET_POSITION = 4
        STOP = 8
        SET_TILT_POSITION = 128

    class CoverEntity(Entity):
        pass

    ha_cov.CoverDeviceClass = CoverDeviceClass
    ha_cov.CoverEntityFeature = CoverEntityFeature
    ha_cov.CoverEntity = CoverEntity

    ha_fan = mkmod("homeassistant.components.fan")

    class FanEntityFeature(int):
        SET_SPEED = 1
        PRESET_MODE = 8
        TURN_OFF = 16
        TURN_ON = 32

    class FanEntity(Entity):
        pass

    ha_fan.FanEntityFeature = FanEntityFeature
    ha_fan.FanEntity = FanEntity

    ha_mp = mkmod("homeassistant.components.media_player")

    class MediaPlayerEntityFeature(int):
        PAUSE = 1
        VOLUME_SET = 4
        VOLUME_MUTE = 8
        PREVIOUS_TRACK = 16
        NEXT_TRACK = 32
        TURN_ON = 128
        TURN_OFF = 256
        SELECT_SOURCE = 2048
        STOP = 4096
        PLAY = 16384

    class MediaPlayerState(str, Enum):
        OFF = "off"
        IDLE = "idle"
        PLAYING = "playing"
        PAUSED = "paused"

    class MediaPlayerEntity(Entity):
        pass

    ha_mp.MediaPlayerEntityFeature = MediaPlayerEntityFeature
    ha_mp.MediaPlayerState = MediaPlayerState
    ha_mp.MediaPlayerEntity = MediaPlayerEntity

    ha_lock = mkmod("homeassistant.components.lock")

    class LockEntity(Entity):
        pass

    ha_lock.LockEntity = LockEntity

    ha_btn = mkmod("homeassistant.components.button")

    class ButtonEntity(Entity):
        pass

    ha_btn.ButtonEntity = ButtonEntity

    ha_sel = mkmod("homeassistant.components.select")

    class SelectEntity(Entity):
        pass

    ha_sel.SelectEntity = SelectEntity

    if "voluptuous" not in sys.modules:
        vol = mkmod("voluptuous")
        vol.Schema = lambda d: d
        vol.Required = lambda k, default=None: k
        vol.Optional = lambda k, default=None: k
        vol.In = lambda choices: choices
        vol.All = lambda *a: a
        vol.Coerce = lambda t: t
        vol.Range = lambda **kw: kw


_install_ha_stubs()

from custom_components.thinkhome_p9s.client import P9SClient  # noqa: E402
from custom_components.thinkhome_p9s.const import (  # noqa: E402
    CONF_COORD_ID,
    CONF_READ_ONLY,
    CURTAIN_VAL_CLOSE,
    CURTAIN_VAL_OPEN,
    CURTAIN_VAL_STOP,
    HW_TYPE_K8PRO,
    HW_TYPE_P8C,
    HW_TYPE_P9C,
    HW_TYPE_P9S,
    HW_TYPE_P9X_CL,
    HW_TYPE_P9X_DN,
    HW_TYPE_P9X_KT,
)
from custom_components.thinkhome_p9s.discovery import (  # noqa: E402
    async_find_gateway_by_coord_id,
)
from custom_components.thinkhome_p9s.protocol import (  # noqa: E402
    AC_OP_POWER,
    AC_OP_TARGET_TEMP,
    CURTAIN_OP_POSITION,
    FLOOR_OP_POWER,
    FLOOR_OP_TARGET_TEMP,
    P9SStateStore,
    StreamParser5A,
    build_5a,
    build_cmd02_challenge,
    build_cmd05_login_ok,
    build_cmd0a_bind,
    build_cmd10_ac,
    build_cmd10_curtain,
    build_cmd10_floor_heat,
    build_cmd10_single_power,
    build_cmd16_heartbeat_ack,
    build_cmdfe_discovery,
    parse_udp1011_beacon,
)


class InMemoryMockP9S:
    """In-process socketpair mock emulating a ThinkHome P9S gateway."""

    def __init__(
        self,
        *,
        coord_id: str,
        mac_hex: str = "AABBCCDDEEFF",
        devices: list[tuple[str, int, tuple[int, int, int], int, bool]],
        initial_ac_routes: list[int] | None = None,
    ) -> None:
        self.coord_id = coord_id.upper()
        self.mac_hex = mac_hex
        self.devices = list(devices)
        self.initial_ac_routes = initial_ac_routes or [2]
        self.logged_in = False
        self.discovery_flag = False
        self.discovery_closed_cleanly = False
        self.present: set[str] = set()
        self.hb_acks_received = 0
        self.cmd10_received: list[tuple[str, int, int]] = []
        self.connections_accepted = 0
        self._writers: list[asyncio.StreamWriter] = []
        self._tasks: list[asyncio.Task[None]] = []

    async def connect(
        self, _host: str, _port: int
    ) -> tuple[asyncio.StreamReader, asyncio.StreamWriter]:
        c_sock, s_sock = socket.socketpair()
        c_sock.setblocking(False)
        s_sock.setblocking(False)
        c_reader, c_writer = await asyncio.open_connection(sock=c_sock)
        s_reader, s_writer = await asyncio.open_connection(sock=s_sock)
        self._tasks.append(asyncio.create_task(self._handle(s_reader, s_writer)))
        return c_reader, c_writer

    async def stop(self) -> None:
        for w in list(self._writers):
            w.close()
        for t in list(self._tasks):
            t.cancel()
        if self._tasks:
            await asyncio.gather(*self._tasks, return_exceptions=True)
        self._tasks.clear()
        self._writers.clear()

    async def drop_all_clients(self) -> None:
        for w in list(self._writers):
            w.close()
            try:
                await w.wait_closed()
            except Exception:
                pass
        self._writers.clear()

    async def push_ac_zone_report(self, tid: str, route: int, room_temp: int) -> None:
        payload = (
            bytes.fromhex(tid)
            + bytes.fromhex("FFFE0181150000")
            + bytes((route, 0x00, 0x00, 0x60, room_temp))
        )
        frame = build_5a(0, 0x90, payload)
        for w in list(self._writers):
            if not w.is_closing():
                w.write(frame)
                await w.drain()

    async def push_late_discovered_device(
        self, tid: str, hw_type: int, ver: tuple[int, int, int], phy: int, init_on: bool = False
    ) -> None:
        """Simulate a new RS-485 sub-device appearing dynamically mid-session."""
        self.devices.append((tid, hw_type, ver, phy, init_on))
        frame = build_5a(0, 0x09, bytes.fromhex(self.coord_id + "0000" + tid))
        for w in list(self._writers):
            if not w.is_closing():
                w.write(frame)
                await w.drain()

    async def _handle(
        self, reader: asyncio.StreamReader, writer: asyncio.StreamWriter
    ) -> None:
        self.connections_accepted += 1
        self._writers.append(writer)
        parser = StreamParser5A()
        try:
            while True:
                chunk = await reader.read(4096)
                if not chunk:
                    break
                for frame in parser.feed(chunk):
                    if frame.cmd == 0x02:
                        writer.write(build_5a(0, 0x03, bytes.fromhex(self.coord_id + "0275")))
                    elif frame.cmd == 0xFE and len(frame.data) >= 12:
                        if frame.data[:8].hex().upper() == self.coord_id and frame.data[10] == 0x00:
                            if frame.data[11] == 0x11:
                                self.discovery_flag = True
                            elif frame.data[11] == 0x10:
                                self.discovery_flag = False
                                self.discovery_closed_cleanly = True
                    elif frame.cmd == 0x05 and frame.data == b"\x01":
                        self.logged_in = True
                        self.present.clear()
                        writer.write(build_5a(0, 0xFE, bytes.fromhex(self.coord_id + "0000001F")))
                        writer.write(build_5a(0, 0x07, bytes.fromhex(self.coord_id + "000106" + self.mac_hex)))
                        writer.write(build_5a(0, 0x07, bytes.fromhex(self.coord_id + "0002050038011d01")))
                        host_dev = next((d for d in self.devices if d[1] == HW_TYPE_P9S), self.devices[0])
                        writer.write(build_5a(0, 0x09, bytes.fromhex(self.coord_id + "0000" + host_dev[0])))
                        if self.discovery_flag:
                            for dev in self.devices:
                                if dev[0] == host_dev[0]:
                                    continue
                                writer.write(build_5a(0, 0x09, bytes.fromhex(self.coord_id + "0000" + dev[0])))
                    elif frame.cmd == 0x0A and len(frame.data) == 11:
                        tid = frame.data[:8].hex().upper()
                        dev = next((d for d in self.devices if d[0] == tid), None)
                        if dev is not None:
                            if frame.data[10] == 1:
                                self.present.add(tid)
                            _, hw, ver, phy, init_on = dev
                            writer.write(build_5a(0, 0xFE, bytes.fromhex(tid + "0000001F")))
                            sub5 = struct.pack(">HBBBB", hw, ver[0], ver[1], ver[2], phy)
                            writer.write(build_5a(0, 0x07, bytes.fromhex(tid + "000506") + sub5))
                            if hw == HW_TYPE_P9C:
                                st_b = 0xFF if init_on else 0x00
                                writer.write(
                                    build_5a(
                                        0,
                                        0x90,
                                        bytes.fromhex(tid + "FFFE018111000001000000") + bytes((st_b,)),
                                    )
                                )
                                writer.write(
                                    build_5a(0, 0x90, bytes.fromhex(tid + "FFFE0181390000010320005654"))
                                )
                                pwr = "0106" if init_on else "0000"
                                writer.write(
                                    build_5a(0, 0x90, bytes.fromhex(tid + "FFFE018139000001012000" + pwr))
                                )
                            elif hw == HW_TYPE_K8PRO:
                                writer.write(build_5a(0, 0x90, bytes.fromhex(tid + "FFFE01813200000200151E00")))
                                writer.write(build_5a(0, 0x90, bytes.fromhex(tid + "FFFE01813200000300320A00")))
                                writer.write(build_5a(0, 0x90, bytes.fromhex(tid + "FFFE01813200000400002A00")))
                            elif hw == HW_TYPE_P9X_KT:
                                for rt in self.initial_ac_routes:
                                    writer.write(
                                        build_5a(
                                            0,
                                            0x90,
                                            bytes.fromhex(tid + "FFFE0181150000")
                                            + bytes((rt, 0x00, 0x00, 0x60, 20 + rt)),
                                        )
                                    )
                    elif frame.cmd == 0x16 and frame.data == b"\xe9":
                        self.hb_acks_received += 1
                    elif frame.cmd == 0x10 and len(frame.data) == 22:
                        tid = frame.data[1:9].hex().upper()
                        fam = frame.data[14]
                        ch = frame.data[17]
                        st = frame.data[21]
                        if self.logged_in and tid in self.present:
                            if fam == 0x11 and st in (0x00, 0xFF):
                                self.cmd10_received.append((tid, ch, st))
                                payload = (
                                    bytes.fromhex(tid)
                                    + bytes.fromhex("FFFE0111110000")
                                    + bytes((ch, 0, 0, 0, st))
                                )
                                writer.write(build_5a(0, 0x90, payload))
                            elif fam == 0x15:
                                op = frame.data[20]
                                self.cmd10_received.append((tid, ch, (op << 8) | st))
                                payload = (
                                    bytes.fromhex(tid)
                                    + bytes.fromhex("FFFE0181150000")
                                    + bytes((ch, 0, 0, op, st))
                                )
                                writer.write(build_5a(0, 0x90, payload))
                            elif fam == 0x16:
                                op = frame.data[19]
                                hi, lo = frame.data[20], frame.data[21]
                                self.cmd10_received.append((tid, ch, (op << 16) | (hi << 8) | lo))
                                payload = (
                                    bytes.fromhex(tid)
                                    + bytes.fromhex("FFFE0181160000")
                                    + bytes((ch, 0, op, hi, lo))
                                )
                                writer.write(build_5a(0, 0x90, payload))
                            elif fam == 0x21:
                                op = frame.data[20]
                                self.cmd10_received.append((tid, ch, (op << 8) | st))
                                payload = (
                                    bytes.fromhex(tid)
                                    + bytes.fromhex("FFFE0111210000")
                                    + bytes((ch, 0, 0, op, st))
                                )
                                writer.write(build_5a(0, 0x90, payload))
                    await writer.drain()
        except Exception:
            pass
        finally:
            if writer in self._writers:
                self._writers.remove(writer)
            writer.close()


class TestProtocolCodecs(unittest.TestCase):
    """Verify protocol framing, checksums, UDP beacon, and multi-device codecs."""

    def test_core_modules_have_no_ha_dependency(self) -> None:
        for fname in ("const.py", "protocol.py", "discovery.py", "client.py"):
            src = (COMP_DIR / fname).read_text(encoding="utf-8")
            tree = ast.parse(src)
            for node in ast.walk(tree):
                if isinstance(node, ast.Import):
                    for alias in node.names:
                        self.assertFalse(alias.name.startswith("homeassistant"))
                elif isinstance(node, ast.ImportFrom) and node.module:
                    self.assertFalse(node.module.startswith("homeassistant"))

    def test_core_5a_frame_codecs(self) -> None:
        parser = StreamParser5A()
        p8c = "081BE101AAAA0001"
        cid = "001AC10499998888"

        self.assertEqual(build_cmd02_challenge(seq=1).hex(), "5aa5010702010203040506e85bb5")
        self.assertEqual(build_cmd05_login_ok(seq=2).hex(), "5aa502020501f95bb5")
        self.assertEqual(build_cmd16_heartbeat_ack(seq=8).hex(), "5aa5080216e9005bb5")

        f_bind = parser.feed(build_cmd0a_bind(p8c, seq=4))[0]
        self.assertEqual(f_bind.cmd, 0x0A)
        self.assertEqual(f_bind.data[:8].hex().upper(), p8c)
        self.assertEqual(f_bind.data[8:], b"\x00\x00\x01")

        f_fe_on = parser.feed(build_cmdfe_discovery(cid, enable=True, seq=2))[0]
        self.assertEqual(f_fe_on.cmd, 0xFE)
        self.assertEqual(f_fe_on.data, bytes.fromhex(cid + "00000011"))

        f_fe_off = parser.feed(build_cmdfe_discovery(cid, enable=False, seq=15))[0]
        self.assertEqual(f_fe_off.cmd, 0xFE)
        self.assertEqual(f_fe_off.data, bytes.fromhex(cid + "00000010"))

        f_on = parser.feed(build_cmd10_single_power(6, p8c, 3, True))[0]
        self.assertEqual(f_on.cmd, 0x10)
        self.assertEqual(f_on.length, 0x17)
        self.assertEqual(f_on.data[1:9].hex().upper(), p8c)
        self.assertEqual(f_on.data[13:15], b"\x10\x11")
        self.assertEqual(f_on.data[17:22], bytes((3, 0, 0, 0xF0, 0xFF)))

        f_off = parser.feed(build_cmd10_single_power(12, p8c, 3, False))[0]
        self.assertEqual(f_off.data[17:22], bytes((3, 0, 0, 0xF0, 0x00)))

    def test_ac_floor_curtain_codecs(self) -> None:
        parser = StreamParser5A()
        store = P9SStateStore()

        # 1. P9X-KT AC CMD 0x10 (family 0x15, DATA[20]=op, DATA[21]=val)
        ac_tid = "162BE40DDDDD0001"
        f_ac_pwr = parser.feed(build_cmd10_ac(1, ac_tid, 2, AC_OP_POWER, 1))[0]
        self.assertEqual(f_ac_pwr.cmd, 0x10)
        self.assertEqual(f_ac_pwr.length, 0x17)
        self.assertEqual(f_ac_pwr.data[13:15], b"\x10\x15")
        self.assertEqual(f_ac_pwr.data[17:22], bytes((2, 0, 0, 0x10, 1)))

        f_ac_tmp = parser.feed(build_cmd10_ac(2, ac_tid, 2, AC_OP_TARGET_TEMP, 26))[0]
        self.assertEqual(f_ac_tmp.data[17:22], bytes((2, 0, 0, 0x40, 26)))

        # 2. P9X-DN Floor Heat CMD 0x10 (family 0x16, op=0x04 inverted wire polarity: 0=ON, 1=OFF)
        dn_tid = "162BE504EEEE0001"
        f_dn_pwr = parser.feed(build_cmd10_floor_heat(3, dn_tid, 1, FLOOR_OP_POWER, 0))[0]
        self.assertEqual(f_dn_pwr.data[13:15], b"\x10\x16")
        self.assertEqual(f_dn_pwr.data[17:22], bytes((1, 0, 0x04, 0x00, 0x00)))

        f_dn_tmp = parser.feed(build_cmd10_floor_heat(4, dn_tid, 1, FLOOR_OP_TARGET_TEMP, 225))[0]
        self.assertEqual(f_dn_tmp.data[17:22], bytes((1, 0, 0x06, 0x00, 0xE1)))

        for raw_attr in (
            bytes((1, 0x00, 0x04, 0x00, 0x00)),  # power ON (wire 0 -> RS-485 01)
            bytes((1, 0x00, 0x06, 0x00, 0xE1)),  # target 22.5°C
            bytes((1, 0x00, 0x08, 0x00, 0xD2)),  # room 21.0°C
            bytes((1, 0x00, 0x09, 0x00, 0x01)),  # valve ON
            bytes((1, 0x00, 0x10, 0x00, 0x02)),  # panel_lock 2
        ):
            frame = parser.feed(
                build_5a(0, 0x90, bytes.fromhex(dn_tid + "FFFE0181160000") + raw_attr)
            )[0]
            store.apply_frame(frame)
        dn_zone = store.floor_zones[(dn_tid, 1)]
        self.assertIs(dn_zone.power_on, True)
        self.assertAlmostEqual(dn_zone.target_temp_c, 22.5)
        self.assertAlmostEqual(dn_zone.room_temp_c, 21.0)
        self.assertIs(dn_zone.valve_on, True)
        self.assertEqual(dn_zone.panel_lock, 2)

        f_dn_off = parser.feed(
            build_5a(
                0,
                0x90,
                bytes.fromhex(dn_tid + "FFFE0181160000") + bytes((1, 0x00, 0x04, 0x00, 0x01)),
            )
        )[0]
        store.apply_frame(f_dn_off)
        self.assertIs(dn_zone.power_on, False)

        # 3. P9X-CL Curtain CMD 0x10 & CMD 0x90 (family 0x21, 0xF2=open, 0xF1=stop, 0xF0=close)
        cl_tid = "161BEA02FFFF0001"
        f_cl_open = parser.feed(build_cmd10_curtain(5, cl_tid, 1, CURTAIN_VAL_OPEN))[0]
        self.assertEqual(f_cl_open.data[13:15], b"\x10\x21")
        self.assertEqual(f_cl_open.data[17:22], bytes((1, 0, 0, CURTAIN_OP_POSITION, 0xF2)))

        f_cl_pos = parser.feed(build_cmd10_curtain(6, cl_tid, 2, 50))[0]
        self.assertEqual(f_cl_pos.data[17:22], bytes((2, 0, 0, CURTAIN_OP_POSITION, 50)))

        frame_closed = parser.feed(
            build_5a(0, 0x90, bytes.fromhex(cl_tid + "FFFE0181210000") + bytes((1, 0, 0, 0x10, 0xF0)))
        )[0]
        store.apply_frame(frame_closed)
        self.assertEqual(store.curtains[(cl_tid, 1)].position, 0)
        self.assertIs(store.curtains[(cl_tid, 1)].moving, False)

        frame_opening = parser.feed(
            build_5a(0, 0x90, bytes.fromhex(cl_tid + "FFFE0111210000") + bytes((1, 0, 0, 0x10, 0xF2)))
        )[0]
        store.apply_frame(frame_opening)
        self.assertIs(store.curtains[(cl_tid, 1)].moving, True)

        frame_stopped = parser.feed(
            build_5a(0, 0x90, bytes.fromhex(cl_tid + "FFFE0181210000") + bytes((1, 0, 0, 0x10, 0xF1)))
        )[0]
        store.apply_frame(frame_stopped)
        self.assertIs(store.curtains[(cl_tid, 1)].moving, False)

        for raw_attr in (
            bytes((1, 0x00, 0x00, 0x10, 75)),
            bytes((1, 0x00, 0x00, 0x20, 30)),
        ):
            frame = parser.feed(
                build_5a(0, 0x90, bytes.fromhex(cl_tid + "FFFE0181210000") + raw_attr)
            )[0]
            store.apply_frame(frame)
        cur = store.curtains[(cl_tid, 1)]
        self.assertEqual(cur.position, 75)
        self.assertIs(cur.moving, False)
        self.assertEqual(cur.tilt, 30)

    def test_udp1011_beacon_parser(self) -> None:
        raw = bytes.fromhex("6116000d01c0a80132001ac104999988889b7117")
        parsed = parse_udp1011_beacon(raw)
        self.assertEqual(parsed, {"ip": "192.168.1.50", "coord_id": "001AC10499998888"})
        self.assertEqual(parse_udp1011_beacon(raw.hex().encode("ascii")), parsed)
        self.assertIsNone(parse_udp1011_beacon(b"noise"))


class TestPureLiveDynamicDiscoveryAndControl(unittest.IsolatedAsyncioTestCase):
    """End-to-end test: zero snapshotted devices, all entities hot-added live from P9S."""

    async def asyncSetUp(self) -> None:
        self.gateway_coord = "001AC10499998888"
        self.tid_p9s = "001AE10499998888"
        self.tid_p8c_a = "081BE101AAAA0001"
        self.tid_p9c_on = "011BE102BBBB0005"
        self.tid_p9c_off = "011BE102BBBB0006"
        self.tid_k8 = "101BE203CCCC0001"
        self.tid_ac = "162BE40DDDDD0001"
        self.tid_dn = "162BE504EEEE0001"
        self.tid_cl = "161BEA02FFFF0001"

        self.mock = InMemoryMockP9S(
            coord_id=self.gateway_coord,
            devices=[
                (self.tid_p9s, HW_TYPE_P9S, (1, 27, 42), 0, False),
                (self.tid_p8c_a, HW_TYPE_P8C, (1, 7, 8), 1, False),
                (self.tid_p9c_on, HW_TYPE_P9C, (1, 9, 48), 5, True),
                (self.tid_p9c_off, HW_TYPE_P9C, (1, 9, 48), 6, False),
                (self.tid_k8, HW_TYPE_K8PRO, (1, 3, 4), 1, False),
                (self.tid_ac, HW_TYPE_P9X_KT, (2, 13, 11), 1, False),
                (self.tid_dn, HW_TYPE_P9X_DN, (1, 0, 13), 1, False),
                (self.tid_cl, HW_TYPE_P9X_CL, (1, 0, 19), 1, False),
            ],
            initial_ac_routes=[2, 3],
        )

    async def asyncTearDown(self) -> None:
        await self.mock.stop()

    async def test_floor_unlock_button_only_controls_selected_zone(self):
        from unittest.mock import patch
        from custom_components.thinkhome_p9s import DOMAIN, ThinkHomeRuntime, button
        from homeassistant.exceptions import HomeAssistantError

        client = P9SClient(
            "192.0.2.44", expected_coord_id=self.gateway_coord, connection_factory=self.mock.connect,
            post_login_wait=0.03, bind_interval=0.01, reconnect_delays=(0.04,),
            discovery_window=0.04,
        )
        self.addAsyncCleanup(client.stop)
        await client.start()
        async with asyncio.timeout(3):
            while not (client.state.ready and self.mock.discovery_closed_cleanly):
                await asyncio.sleep(0.005)
        runtime = ThinkHomeRuntime(client, self.gateway_coord)
        hass = types.SimpleNamespace(data={DOMAIN: {"entry": runtime}})
        entry = types.SimpleNamespace(entry_id="entry", async_on_unload=self.addCleanup)
        buttons = []
        await button.async_setup_entry(hass, entry, buttons.extend)

        def unlocks():
            return [b for b in buttons if isinstance(b, button.ThinkHomeUnlockFloorPanelButton)]

        async def report(route, value, sub=0x81):
            body = bytes.fromhex(self.tid_dn + "FFFE01") + bytes((sub, 0x16, 0, 0, route, 0, 0x10, 0, value))
            await client._handle_frame(StreamParser5A().feed(build_5a(0, 0x90, body))[0])

        self.assertEqual([b._route for b in unlocks()], [1, 2, 3, 4])
        await report(2, 2)
        await report(6, 2)
        await report(6, 2)
        self.assertEqual([(b._tid, b._route) for b in unlocks()],
                         [(self.tid_dn, n) for n in (1, 2, 3, 4, 6)])
        unlock = unlocks()[1]
        client.state.ready = False
        self.assertFalse(unlock.available)
        with self.assertRaisesRegex(HomeAssistantError, "未就绪"):
            await unlock.async_press()
        client.state.ready = True
        runtime.read_only = True
        with self.assertRaisesRegex(HomeAssistantError, "只读"):
            await unlock.async_press()
        runtime.read_only = False
        self.assertFalse(self.mock.cmd10_received)
        self.assertTrue(unlock.available)
        await unlock.async_press()
        self.assertEqual(self.mock.cmd10_received, [(self.tid_dn, 2, 0x100000)])
        self.assertEqual(client.state.floor_zones[self.tid_dn, 2].panel_lock, 0)
        self.assertEqual(client.state.floor_zones[self.tid_dn, 6].panel_lock, 2)

        # A different zone unlocking and the requested zone still locked cannot confirm.
        async def mismatched_replies(raw):
            self.assertEqual(raw, build_cmd10_floor_heat(raw[2], self.tid_dn, 6, 0x10, 0))
            await report(2, 0, 0x11)
            await report(6, 2)

        send_lock = client.async_set_floor_panel_lock
        with patch.object(client, "_send_raw", mismatched_replies), patch.object(
            client, "async_set_floor_panel_lock", lambda *args: send_lock(*args, timeout=0.02)
        ):
            with self.assertRaisesRegex(HomeAssistantError, "未收到.*解锁确认"):
                await unlocks()[-1].async_press()
        self.assertEqual(client.state.floor_zones[self.tid_dn, 6].panel_lock, 2)
        self.assertFalse(client._pending_cmd_acks)

    async def test_live_hot_add_all_platforms_and_default_writable(self) -> None:
        pkg = importlib.import_module("custom_components.thinkhome_p9s")
        light_mod = importlib.import_module("custom_components.thinkhome_p9s.light")
        switch_mod = importlib.import_module("custom_components.thinkhome_p9s.switch")
        sensor_mod = importlib.import_module("custom_components.thinkhome_p9s.sensor")
        bs_mod = importlib.import_module("custom_components.thinkhome_p9s.binary_sensor")
        clim_mod = importlib.import_module("custom_components.thinkhome_p9s.climate")
        cov_mod = importlib.import_module("custom_components.thinkhome_p9s.cover")
        ha_exc = sys.modules["homeassistant.exceptions"].HomeAssistantError
        hvac_mode_cls = sys.modules["homeassistant.components.climate"].HVACMode

        client = P9SClient(
            "192.168.1.50",
            3030,
            expected_coord_id=self.gateway_coord,
            post_login_wait=0.1,
            bind_interval=0.02,
            discovery_window=0.25,
            reconnect_delays=(0.05, 0.1),
            read_timeout=10.0,
            connection_factory=self.mock.connect,
        )
        runtime = pkg.ThinkHomeRuntime(client=client, coord_id=self.gateway_coord, read_only=False)

        lights_added: list = []
        switches_added: list = []
        sensors_added: list = []
        climates_added: list = []
        covers_added: list = []

        lm = light_mod.DynamicLightManager(runtime, lights_added.extend)
        sm = switch_mod.DynamicSwitchManager(runtime, switches_added.extend)
        sensm = sensor_mod.DynamicSensorManager(runtime, sensors_added.extend)
        cm = clim_mod.DynamicClimateManager(runtime, climates_added.extend)
        covm = cov_mod.DynamicCoverManager(runtime, covers_added.extend)
        sensors_added.extend(sensm.build_gateway_sensors())

        unsubs = [
            client.add_listener(lm.sync_live_entities),
            client.add_listener(sm.sync_live_entities),
            client.add_listener(sensm.sync_live_entities),
            client.add_listener(cm.sync_live_entities),
            client.add_listener(covm.sync_live_entities),
        ]

        await client.start()
        try:
            await client.wait_ready(timeout=5.0)
            await asyncio.sleep(0.35)

            self.assertEqual(len(client.state.discovered_terminals), 8)
            self.assertEqual(len(self.mock.present), 8)
            self.assertTrue(self.mock.discovery_closed_cleanly)

            self.assertEqual(len(lights_added), 10)  # 8 P8C relay lights + 2 K8pro panel RGB config lights
            self.assertEqual(len([e for e in lights_added if isinstance(e, light_mod.ThinkHomeLight)]), 8)
            self.assertEqual(len([e for e in lights_added if isinstance(e, light_mod.ThinkHomePanelColorLight)]), 2)
            self.assertEqual(len(switches_added), 5)  # 2 P9C switches + 3 K8pro display config switches
            self.assertEqual(len([e for e in switches_added if isinstance(e, switch_mod.ThinkHomeRelaySwitch)]), 2)
            self.assertEqual(len([e for e in switches_added if isinstance(e, switch_mod.ThinkHomePanelDisplaySwitch)]), 3)
            self.assertGreaterEqual(client.state.time_sync_count, 1)
            self.assertEqual(len(sensors_added), 15)  # 14 original + 1 K8pro diagnostic panel_bindings sensor
            self.assertEqual(
                len([e for e in sensors_added if e._spec.key == "panel_bindings"]),
                1,
            )
            self.assertEqual(len(climates_added), 6)
            self.assertEqual(len(covers_added), 2)

            light_ch3 = next(e for e in lights_added if e._tid == self.tid_p8c_a and e._channel == 3)
            await light_ch3.async_turn_on()
            self.assertIs(light_ch3.is_on, True)

            sw_by_tid = {e._tid: e for e in switches_added}
            await sw_by_tid[self.tid_p9c_off].async_turn_on()
            self.assertIs(sw_by_tid[self.tid_p9c_off].is_on, True)
            await sw_by_tid[self.tid_p9c_on].async_turn_off()
            self.assertIs(sw_by_tid[self.tid_p9c_on].is_on, False)
            self.assertAlmostEqual(
                sw_by_tid[self.tid_p9c_on].extra_state_attributes["voltage_v"], 221.0
            )

            ac_z2 = next(e for e in climates_added if e._tid == self.tid_ac and e._route == 2)
            await ac_z2.async_set_hvac_mode(hvac_mode_cls.COOL)
            self.assertEqual(ac_z2.hvac_mode, hvac_mode_cls.COOL)
            await ac_z2.async_set_temperature(temperature=25.0)
            self.assertAlmostEqual(ac_z2.native_target_temperature, 25.0)
            await ac_z2.async_set_fan_mode("high")
            self.assertEqual(ac_z2.fan_mode, "high")
            await ac_z2.async_set_hvac_mode(hvac_mode_cls.OFF)
            self.assertEqual(ac_z2.hvac_mode, hvac_mode_cls.OFF)

            dn_z1 = next(e for e in climates_added if e._tid == self.tid_dn and e._route == 1)
            await dn_z1.async_set_hvac_mode(hvac_mode_cls.HEAT)
            self.assertEqual(dn_z1.hvac_mode, hvac_mode_cls.HEAT)
            await dn_z1.async_set_temperature(temperature=22.5)
            self.assertAlmostEqual(dn_z1.native_target_temperature, 22.5)
            await dn_z1.async_set_hvac_mode(hvac_mode_cls.OFF)
            self.assertEqual(dn_z1.hvac_mode, hvac_mode_cls.OFF)

            cur_1 = next(e for e in covers_added if e._tid == self.tid_cl and e._route == 1)
            await cur_1.async_open_cover()
            await asyncio.sleep(0.05)
            self.assertIs(cur_1.is_opening, True)
            await cur_1.async_set_cover_position(position=60)
            await asyncio.sleep(0.05)
            self.assertEqual(cur_1.current_cover_position, 60)
            self.assertIs(cur_1.is_closed, False)
            await cur_1.async_stop_cover()
            await cur_1.async_close_cover()
            await asyncio.sleep(0.05)
            self.assertIs(cur_1.is_closing, True)

            tid_p8c_new = "081BE101AAAA0002"
            await self.mock.push_late_discovered_device(tid_p8c_new, HW_TYPE_P8C, (1, 7, 8), 2)
            await self.mock.push_ac_zone_report(self.tid_ac, 4, 23)
            await asyncio.sleep(0.1)
            self.assertEqual(len(lights_added), 18)  # 16 P8C relay lights + 2 K8pro panel RGB config lights
            self.assertEqual(len(climates_added), 7)
            new_light = next(e for e in lights_added if e._tid == tid_p8c_new and e._channel == 1)
            await new_light.async_turn_on()
            self.assertIs(new_light.is_on, True)

            runtime.read_only = True
            with self.assertRaises(ha_exc):
                await light_ch3.async_turn_off()
            with self.assertRaises(ha_exc):
                await sw_by_tid[self.tid_p9c_off].async_turn_off()
            with self.assertRaises(ha_exc):
                await ac_z2.async_set_temperature(temperature=24.0)
            with self.assertRaises(ha_exc):
                await dn_z1.async_set_hvac_mode(hvac_mode_cls.HEAT)
            with self.assertRaises(ha_exc):
                await cur_1.async_open_cover()

            gw = bs_mod.ThinkHomeGatewayConnectivity(runtime)
            self.assertTrue(gw.is_on)
            self.assertEqual(gw.extra_state_attributes["discovered_terminals"], 9)
        finally:
            for u in unsubs:
                u()
            await client.stop()

    async def test_instant_config_flow_stores_no_locked_device_list(self) -> None:
        cf_mod = importlib.import_module("custom_components.thinkhome_p9s.config_flow")
        flow = cf_mod.ThinkHomeP9SConfigFlow()
        menu = await flow.async_step_user()
        self.assertEqual(menu["type"], "menu")
        self.assertEqual(menu["menu_options"], ["scan_lan", "manual"])

        orig_probe = cf_mod.async_probe_p9s

        async def _fake_probe(host: str, port: int = 3030, timeout: float = 10.0):
            return await orig_probe(host, port, timeout=2.0, connection_factory=self.mock.connect)

        cf_mod.async_probe_p9s = _fake_probe
        try:
            res = await flow.async_step_manual({"host": "192.168.1.50", "port": 3030})
            self.assertEqual(res["type"], "create_entry")
            self.assertEqual(set(res["data"].keys()), {"host", "port", CONF_COORD_ID})
            self.assertEqual(res["data"][CONF_COORD_ID], self.gateway_coord)
            self.assertFalse(res["options"][CONF_READ_ONLY])
        finally:
            cf_mod.async_probe_p9s = orig_probe

    async def test_dhcp_ip_change_and_ip_collision_self_healing(self) -> None:
        """Verify automatic IP migration by coord_id when DHCP changes P9S IP."""
        decoy_mock = InMemoryMockP9S(
            coord_id="001AC104DEADBEEF",
            devices=[("001AE104DEADBEEF", HW_TYPE_P9S, (1, 27, 42), 0, False)],
        )
        lan_table: dict[str, InMemoryMockP9S] = {
            "192.168.1.50": self.mock,
            "192.168.1.120": decoy_mock,
        }

        async def lan_connect(host: str, port: int):
            target = lan_table.get(host)
            if target is None:
                raise ConnectionRefusedError(f"No host at {host}:{port}")
            return await target.connect(host, port)

        async def fast_rediscover(coord_id: str, prefix: str | None, port: int):
            return await async_find_gateway_by_coord_id(
                coord_id,
                subnet_prefix=prefix,
                port=port,
                rounds=1,
                round_interval=0.05,
                connect_timeout=0.3,
                listen_udp1011=False,
                connection_factory=lan_connect,
            )

        migrated_hosts: list[str] = []
        client = P9SClient(
            "192.168.1.50",
            3030,
            expected_coord_id=self.gateway_coord,
            on_host_changed=migrated_hosts.append,
            post_login_wait=0.05,
            bind_interval=0.02,
            discovery_window=0.2,
            reconnect_delays=(0.03, 0.03),
            rediscover_after_failures=2,
            rediscover_cooldown=0.0,
            connection_factory=lan_connect,
            rediscover_fn=fast_rediscover,
        )
        await client.start()
        try:
            await client.wait_ready(timeout=5.0)
            self.assertEqual(client.host, "192.168.1.50")

            # Scenario 1: DHCP moves P9S from .50 -> .188
            del lan_table["192.168.1.50"]
            lan_table["192.168.1.188"] = self.mock
            await self.mock.drop_all_clients()
            await asyncio.sleep(0.05)

            await client.wait_ready(timeout=5.0)
            self.assertEqual(client.host, "192.168.1.188")
            self.assertEqual(migrated_hosts, ["192.168.1.188"])
            self.assertEqual(client.ip_migration_count, 1)
            self.assertTrue(await client.async_set_switch(self.tid_p8c_a, 2, True))

            # Scenario 2: DHCP IP collision — decoy P9S takes .188, real P9S moves to .201
            lan_table["192.168.1.188"] = decoy_mock
            lan_table["192.168.1.201"] = self.mock
            await self.mock.drop_all_clients()
            await asyncio.sleep(0.05)

            await client.wait_ready(timeout=5.0)
            self.assertEqual(client.host, "192.168.1.201")
            self.assertEqual(migrated_hosts, ["192.168.1.188", "192.168.1.201"])
            self.assertEqual(client.ip_migration_count, 2)
            self.assertEqual(decoy_mock.cmd10_received, [])
            self.assertTrue(await client.async_set_switch(self.tid_p8c_a, 2, False))
        finally:
            await client.stop()
            await decoy_mock.stop()


class TestV050UniversalFamiliesAndPlatforms(unittest.IsolatedAsyncioTestCase):
    """Verify v0.5.0 full firmware-verified families, codecs, platforms & raw services."""

    def test_v050_firmware_verified_codecs_and_state_decoding(self) -> None:
        from custom_components.thinkhome_p9s.const import (
            FAM_CURTAIN,
            FAM_CURTAIN_GRP,
            FAM_KEYPAD_10,
            FAM_METER,
        )
        from custom_components.thinkhome_p9s.protocol import (
            CURTAIN_GRP_OP_POS,
            CURTAIN_OP_QUERY,
            DIM_OP_BRIGHTNESS,
            DIM_OP_CCT,
            FA_OP_TARGET_HUM,
            FA_OP_TARGET_TEMP,
            MUS_OP_VOLUME,
            RGBW_OP_RGB,
            RGBW_OP_TWO_BYTE,
            SEC_CFG_OP_B2,
            build_cmd10_curtain_group,
            build_cmd10_dimmer,
            build_cmd10_f1_lock,
            build_cmd10_fresh_air,
            build_cmd10_keypad_scene,
            build_cmd10_music,
            build_cmd10_query,
            build_cmd10_raw,
            build_cmd10_rgbw,
            build_cmd10_security_cfg,
        )

        parser = StreamParser5A()
        store = P9SStateStore()
        tid = "AA03000000000017"

        # 0x12 Dimmer brightness + 2B CCT
        f_dim_bri = parser.feed(build_cmd10_dimmer(1, tid, 2, DIM_OP_BRIGHTNESS, 75))[0]
        self.assertEqual(f_dim_bri.data[13:15], b"\x10\x12")
        self.assertEqual(f_dim_bri.data[20:22], bytes((0x00, 75)))
        f_dim_cct = parser.feed(build_cmd10_dimmer(2, tid, 2, DIM_OP_CCT, 4000))[0]
        self.assertEqual(len(f_dim_cct.data), 23)
        self.assertEqual(f_dim_cct.data[20:23], bytes((0xA4, 0x0F, 0xA0)))

        # 0x17 Fresh Air target_temp / target_hum
        f_fa = parser.feed(build_cmd10_fresh_air(3, tid, 1, FA_OP_TARGET_TEMP, 23))[0]
        self.assertEqual(f_fa.data[14], 0x17)
        self.assertEqual(f_fa.data[19], FA_OP_TARGET_TEMP)
        self.assertEqual(f_fa.data[21], 23)
        f_fah = parser.feed(build_cmd10_fresh_air(4, tid, 1, FA_OP_TARGET_HUM, 55))[0]
        self.assertEqual(f_fah.data[19], FA_OP_TARGET_HUM)

        # 0x18 Music volume + variable-length track title (L14494)
        f_mu = parser.feed(build_cmd10_music(5, tid, 1, MUS_OP_VOLUME, 42))[0]
        self.assertEqual(f_mu.data[14], 0x18)
        self.assertEqual(f_mu.data[20:22], bytes((MUS_OP_VOLUME, 42)))
        title_bytes = "夜曲".encode("utf-8")
        mu_rx = parser.feed(
            build_5a(
                0,
                0x90,
                bytes.fromhex(tid + "FFFE0181180000")
                + bytes((1, 0x00, 0x01, 0x40, len(title_bytes)))
                + title_bytes,
            )
        )[0]
        store.apply_frame(mu_rx)
        self.assertEqual(store.music_zones[(tid, 1)].track_title, "夜曲")

        # 0x19 RGBW (FUN_080258d4): RGB + 2B CCT over sel=0x10 (op=0x02, DATA[20..21])
        f_rgb = parser.feed(build_cmd10_rgbw(6, tid, 1, RGBW_OP_RGB, 255, 128, 32))[0]
        self.assertEqual(f_rgb.data[14], 0x19)
        self.assertEqual(f_rgb.data[18:22], bytes((0x00, 255, 128, 32)))
        f_rgbcct = parser.feed(build_cmd10_rgbw(7, tid, 1, RGBW_OP_TWO_BYTE, 0, 0x0F, 0xA0))[0]
        self.assertEqual(f_rgbcct.data[18:22], bytes((0x02, 0, 0x0F, 0xA0)))

        # 0x91 F1 Smart Lock (sel=0x0F, d18=0xD1)
        f_lk = parser.feed(build_cmd10_f1_lock(8, tid, unlock=True))[0]
        self.assertEqual(f_lk.data[13:15], b"\x0f\x91")
        self.assertEqual(f_lk.data[18], 0xD1)
        self.assertEqual(f_lk.data[21], 1)

        # 0x31 Security write MUST use sel=0x0F, 24B DATA (FUN_08026d48)
        f_sec = parser.feed(build_cmd10_security_cfg(9, tid, 2, SEC_CFG_OP_B2, 1))[0]
        self.assertEqual(len(f_sec.data), 24)
        self.assertEqual(f_sec.data[13:15], b"\x0f\x31")
        self.assertEqual(f_sec.data[17], 2)
        self.assertEqual(f_sec.data[21:24], bytes((SEC_CFG_OP_B2, 0x00, 0x01)))

        # 0x41/0x51 Keypad/Scene byte order (L20356/L20386): DATA[20]=param, DATA[21]=op
        f_kp = parser.feed(build_cmd10_keypad_scene(10, tid, FAM_KEYPAD_10, 4, op=0x02, param=0x77))[0]
        self.assertEqual(f_kp.data[14], FAM_KEYPAD_10)
        self.assertEqual(f_kp.data[20:22], bytes((0x77, 0x02)))

        # 0x22 Curtain group + Active queries (0x21 op=0x90 & 0x39 sel=0x20)
        f_cg = parser.feed(build_cmd10_curtain_group(11, tid, 1, CURTAIN_GRP_OP_POS, 50))[0]
        self.assertEqual(f_cg.data[14], FAM_CURTAIN_GRP)
        f_qc = parser.feed(build_cmd10_query(12, tid, FAM_CURTAIN, 2))[0]
        self.assertEqual(f_qc.data[13:15], b"\x10\x21")
        self.assertEqual(f_qc.data[20], CURTAIN_OP_QUERY)
        f_qm = parser.feed(build_cmd10_query(13, tid, FAM_METER, 1, 0x03))[0]
        self.assertEqual(f_qm.data[13:15], b"\x20\x39")
        self.assertEqual(f_qm.data[18], 0x03)

        # 0x32 negative temp (-4.50 C) + lux (350 = 3*100+50) + PM2.5 + CO2 + PM10
        for rt, attr in (
            (2, bytes((0x01, 4, 50, 0))),
            (4, bytes((0x00, 3, 50, 0))),
            (5, bytes((0x00, 0, 35, 0))),
            (6, bytes((0x00, 6, 40, 0))),
            (9, bytes((0x00, 0, 52, 0))),
        ):
            store.apply_frame(
                parser.feed(build_5a(0, 0x90, bytes.fromhex(tid + "FFFE0181320000") + bytes((rt,)) + attr))[0]
            )
        self.assertAlmostEqual(store.env_sensors[tid].temp_c, -4.5)
        self.assertEqual(store.env_sensors[tid].illuminance_lux, 350)
        self.assertEqual(store.env_sensors[tid].pm25, 35)
        self.assertEqual(store.env_sensors[tid].co2, 640)
        self.assertEqual(store.env_sensors[tid].pm10, 52)

        # 0x39 extended power_factor (0x05), temp (0x06), freq (0x08)
        for metric, raw4 in (
            (0x05, bytes((0x00, 0x00, 0x00, 0x62))),  # 0.98
            (0x06, bytes((0x00, 0x00, 0x0B, 0xB8))),  # 30.00 C
            (0x08, bytes((0x00, 0x00, 0x13, 0x88))),  # 50.00 Hz
        ):
            store.apply_frame(
                parser.feed(build_5a(0, 0x90, bytes.fromhex(tid + "FFFE018139000001") + bytes((metric,)) + raw4))[0]
            )
        self.assertAlmostEqual(store.power_meters[tid].power_factor, 0.98)
        self.assertAlmostEqual(store.power_meters[tid].temp_c, 30.0)
        self.assertAlmostEqual(store.power_meters[tid].freq_hz, 50.0)

        # Raw passthrough builder + RX fallback
        f_raw = parser.feed(build_cmd10_raw(14, tid, 0x10, 0x71, 1, 2, 0, 0, 9))[0]
        self.assertEqual(f_raw.data[14], 0x71)
        store.apply_frame(
            parser.feed(build_5a(0, 0x90, bytes.fromhex(tid + "FFFE01817100000102000009")))[0]
        )
        self.assertEqual(store.raw_devices[(tid, 0x71, 1)].last_attr, bytes((2, 0, 0, 9)))

    async def test_v050_universal_platforms_dimmer_rgbw_fan_music_security_lock(self) -> None:
        from custom_components.thinkhome_p9s.const import (
            HW_TYPE_DIMMER_CCT,
            HW_TYPE_P9X_XF,
            HW_TYPE_P9X_YY,
            HW_TYPE_RGBW_2CH,
            HW_TYPE_SECURITY,
        )
        from custom_components.thinkhome_p9s.protocol import F1LockState

        pkg = importlib.import_module("custom_components.thinkhome_p9s")
        light_mod = importlib.import_module("custom_components.thinkhome_p9s.light")
        fan_mod = importlib.import_module("custom_components.thinkhome_p9s.fan")
        mp_mod = importlib.import_module("custom_components.thinkhome_p9s.media_player")
        bs_mod = importlib.import_module("custom_components.thinkhome_p9s.binary_sensor")
        lock_mod = importlib.import_module("custom_components.thinkhome_p9s.lock")
        sens_mod = importlib.import_module("custom_components.thinkhome_p9s.sensor")
        ha_exc = sys.modules["homeassistant.exceptions"].HomeAssistantError

        client = P9SClient("192.168.1.99", 3030)
        client.state.connected = True
        client.state.ready = True
        sent_frames: list[bytes] = []

        async def _capture_raw(raw: bytes) -> None:
            sent_frames.append(raw)

        client._send_raw = _capture_raw  # type: ignore[method-assign]
        runtime = pkg.ThinkHomeRuntime(client=client, coord_id="001AC10499998888", read_only=False)

        tid_dim = "AA03000000000017"
        tid_rgb = "AA0900000000000D"
        tid_xf = "AA06000000000082"
        tid_yy = "AA08000000000083"
        tid_sec = "AA10000000000015"
        tid_lk = "AA09000000000091"

        for tid, hw in (
            (tid_dim, HW_TYPE_DIMMER_CCT),
            (tid_rgb, HW_TYPE_RGBW_2CH),
            (tid_xf, HW_TYPE_P9X_XF),
            (tid_yy, HW_TYPE_P9X_YY),
            (tid_sec, HW_TYPE_SECURITY),
        ):
            t = client.state._ensure_discovered(tid)
            t.hw_type = hw
            client._session_bound.add(tid)
        client._session_bound.add(tid_lk)
        client.state.f1_locks[(tid_lk, 1)] = F1LockState(locked=True)

        # Feed live IAQ & music track title frames
        parser = StreamParser5A()
        client.state.apply_frame(
            parser.feed(build_5a(0, 0x90, bytes.fromhex(tid_xf + "FFFE01811700000100500012")))[0]
        )
        client.state.apply_frame(
            parser.feed(build_5a(0, 0x90, bytes.fromhex(tid_sec + "FFFE01813100000100000001")))[0]
        )
        client.state.apply_frame(
            parser.feed(build_5a(0, 0x90, bytes.fromhex(tid_yy + "FFFE018118000001000140044A617A7A")))[0]
        )

        lights: list = []
        fans: list = []
        players: list = []
        bsecs: list = []
        locks: list = []
        sensors: list = []

        light_mod.DynamicLightManager(runtime, lights.extend).sync_live_entities()
        fan_mod.DynamicFreshAirManager(runtime, fans.extend).sync_live_entities()
        mp_mod.DynamicMusicManager(runtime, players.extend).sync_live_entities()
        bs_mod.DynamicReadOnlyTerminalManager(runtime, bsecs.extend).sync_live_entities()
        lock_mod.DynamicLockManager(runtime, locks.extend).sync_live_entities()
        sens_mod.DynamicSensorManager(runtime, sensors.extend).sync_live_entities()

        self.assertEqual(len(lights), 4)  # 2 dimmer-cct + 2 rgbw
        self.assertEqual(len(fans), 1)
        self.assertEqual(len(players), 1)
        self.assertEqual(len(bsecs), 1)
        self.assertEqual(len(locks), 1)
        self.assertTrue(any(s._spec.key == "fa_1_pm25" and s.native_value == 18 for s in sensors))
        self.assertEqual(players[0].media_title, "Jazz")
        self.assertIs(bsecs[0].is_on, True)

        # Control dimmer, rgbw, fan, music, lock
        dim_ent = next(e for e in lights if isinstance(e, light_mod.ThinkHomeDimmerLight))
        rgb_ent = next(e for e in lights if isinstance(e, light_mod.ThinkHomeRGBWLight))
        await dim_ent.async_turn_on(brightness=128, color_temp_kelvin=3500)
        await rgb_ent.async_turn_on(rgb_color=(255, 100, 20), brightness=200)
        await fans[0].async_turn_on(percentage=75, preset_mode="heat_exchange")
        await players[0].async_media_play()
        await players[0].async_set_volume_level(0.45)
        await locks[0].async_unlock()
        self.assertIs(locks[0].is_locked, False)
        self.assertGreaterEqual(len(sent_frames), 8)

        # Read-only mode blocks all writes
        runtime.read_only = True
        with self.assertRaises(ha_exc):
            await dim_ent.async_turn_off()
        with self.assertRaises(ha_exc):
            await rgb_ent.async_turn_off()
        with self.assertRaises(ha_exc):
            await fans[0].async_turn_off()
        with self.assertRaises(ha_exc):
            await players[0].async_media_pause()
        with self.assertRaises(ha_exc):
            await locks[0].async_lock()


class TestK8ProTimeAndDisplayRules(unittest.IsolatedAsyncioTestCase):
    """Verify K8pro time sync (CMD 0x07/0x08 sub 3) & display rules (0x62 sel=0x0F / sub=0x1F)."""

    def test_cmd08_time_sync_and_cmd07_sub3_codec(self) -> None:
        from datetime import datetime
        from custom_components.thinkhome_p9s.protocol import (
            build_cmd08_time_sync,
            decode_p9s_datetime,
        )

        coord = "001AC10499998888"
        dt = datetime(2026, 12, 2, 16, 31, 13)  # Wednesday -> isoweekday=3
        frame = build_cmd08_time_sync(0x51, coord, dt)
        # Verify exact golden bytes (LEN=0x14, 27B total, LE year 2026 = 0x07EA -> EA 07)
        self.assertEqual(len(frame), 27)
        self.assertEqual(
            frame.hex().upper(),
            "5AA5511408001AC10499998888000308EA070C0203101F0D8D5BB5",
        )

        parser = StreamParser5A()
        store = P9SStateStore()
        # Simulate P9S sending CMD 0x07 sub 3 with 2020-01-01 00:05:10
        req_frame = build_5a(
            0x01,
            0x07,
            bytes.fromhex(coord + "000308E40701010300050A"),
        )
        evs = store.apply_frame(parser.feed(req_frame)[0])
        self.assertEqual(len(evs), 1)
        self.assertEqual(evs[0]["type"], "time_request")
        self.assertEqual(store.gateway_time["year"], 2020)
        self.assertEqual(store.gateway_time["minute"], 5)
        self.assertEqual(decode_p9s_datetime(bytes.fromhex("EA070C0203101F0D"))["year"], 2026)

    def test_panel_62_codecs_color_scaling_and_rx_decode(self) -> None:
        from custom_components.thinkhome_p9s.const import (
            PANEL_ITEM_POWER,
            PANEL_ITEM_TEMP,
            PANEL_ITEM_TIME,
            PANEL_NIGHT_ALWAYS_ON,
            PANEL_NIGHT_DIM_AT_NIGHT,
            PANEL_OP_BG_COLOR,
            PANEL_OP_IND_COLOR,
        )
        from custom_components.thinkhome_p9s.protocol import (
            build_cmd10_panel_color,
            build_cmd10_panel_night_mode,
            build_cmd10_panel_show_item,
            panel_rgb_7to8,
            panel_rgb_8to7,
        )

        coord = "001AC10499998888"
        k8 = "101BE203CCCC0001"

        # 7-bit <-> 8-bit boundary round-trip
        self.assertEqual(panel_rgb_8to7(255, 128, 0), (127, 64, 0))
        self.assertEqual(panel_rgb_7to8(127, 0, 127), (255, 0, 255))

        # Verify exact golden TX frames (39 bytes, LEN=0x20)
        f_a1 = build_cmd10_panel_show_item(0x62, k8, PANEL_ITEM_TIME, True)
        self.assertEqual(len(f_a1), 39)
        self.assertEqual(
            f_a1.hex().upper(),
            "5AA562201000101BE203CCCC0001000000000F62000001A10104000000000000000000002E5BB5",
        )
        f_a3 = build_cmd10_panel_night_mode(0x61, coord, PANEL_NIGHT_ALWAYS_ON)
        self.assertEqual(
            f_a3.hex().upper(),
            "5AA561201000001AC10499998888000000000F62000001A3000100000000000000000000B85BB5",
        )
        f_a4 = build_cmd10_panel_color(0x63, coord, PANEL_OP_BG_COLOR, 255, 255, 255)
        self.assertEqual(
            f_a4.hex().upper(),
            "5AA563201000001AC10499998888000000000F62000001A4007F7F7F00000000000000003B5BB5",
        )
        f_a5 = build_cmd10_panel_color(0x64, coord, PANEL_OP_IND_COLOR, 0, 255, 0)
        self.assertEqual(
            f_a5.hex().upper(),
            "5AA564201000001AC10499998888000000000F62000001A500007F000000000000000000385BB5",
        )

        # Decode real K8pro CMD 0x90 sub=0x1F fam=0x62 frames
        parser = StreamParser5A()
        store = P9SStateStore()
        rx_bodies = [
            "000001A1020100000000000000000000",  # power OFF
            "000001A1010300000000000000000000",  # temp ON
            "000001A1010400000000000000000000",  # time ON
            "000001A3000200000000000000000000",  # night_off
            "000001A4007F7F7F0000000000000000",  # bg white
            "000001A500007F000000000000000000",  # ind green
        ]
        for body_hex in rx_bodies:
            fr = build_5a(0, 0x90, bytes.fromhex(k8 + "FFFE011F62" + body_hex))
            store.apply_frame(parser.feed(fr)[0])

        self.assertIs(store.panel_displays[k8].show_power, False)
        self.assertIs(store.panel_displays[k8].show_temp, True)
        self.assertIs(store.panel_displays[k8].show_time, True)
        self.assertEqual(store.panel_global.night_mode, PANEL_NIGHT_DIM_AT_NIGHT)
        self.assertEqual(store.panel_global.bg_rgb, (255, 255, 255))
        self.assertEqual(store.panel_global.ind_rgb, (0, 255, 0))
        # Ensure 0x1F/0x62 did NOT pollute raw_devices
        self.assertEqual(len(store.raw_devices), 0)

    async def test_ha_k8pro_entities_auto_sync_and_slot0_bind(self) -> None:
        from custom_components.thinkhome_p9s.const import (
            HW_TYPE_K8PRO,
            HW_TYPE_P9S,
            PANEL_NIGHT_MODE_MAP,
            PANEL_NIGHT_WHEN_DEVICE_ON,
        )

        pkg = importlib.import_module("custom_components.thinkhome_p9s")
        btn_mod = importlib.import_module("custom_components.thinkhome_p9s.button")
        sel_mod = importlib.import_module("custom_components.thinkhome_p9s.select")
        light_mod = importlib.import_module("custom_components.thinkhome_p9s.light")
        sw_mod = importlib.import_module("custom_components.thinkhome_p9s.switch")
        ent_cat = sys.modules["homeassistant.helpers.entity"].EntityCategory
        ha_exc = sys.modules["homeassistant.exceptions"].HomeAssistantError

        coord = "001AC10499998888"
        slot0 = "001AE10499998888"
        k8 = "101BE203CCCC0001"

        client = P9SClient("192.168.1.99", 3030)
        client.state.connected = True
        client.state.ready = True
        client.state.coord_id = coord
        client.state.host_tid = slot0
        sent_frames: list[bytes] = []

        class _DummyWriter:
            def is_closing(self) -> bool:
                return False

        client._writer = _DummyWriter()  # type: ignore[assignment]

        async def _capture_raw(raw: bytes) -> None:
            sent_frames.append(raw)

        client._send_raw = _capture_raw  # type: ignore[method-assign]
        runtime = pkg.ThinkHomeRuntime(client=client, coord_id=coord, read_only=False)

        t_host = client.state._ensure_discovered(slot0)
        t_host.hw_type = HW_TYPE_P9S
        t_k8 = client.state._ensure_discovered(k8)
        t_k8.hw_type = HW_TYPE_K8PRO
        client._session_bound.add(k8)

        # Auto-reply CMD 0x08 sub 3 when P9S sends CMD 0x07 sub 3
        parser = StreamParser5A()
        req = build_5a(1, 0x07, bytes.fromhex(coord + "000308E407010103000000"))
        await client._handle_frame(parser.feed(req)[0])
        self.assertEqual(client.state.time_sync_count, 1)
        self.assertTrue(any(f[4] == 0x08 and f[14] == 0x03 for f in sent_frames))

        # Instantiate config entities
        btn = btn_mod.ThinkHomeSyncTimeButton(runtime)
        selects: list = []
        lights: list = []
        switches: list = []
        sel_mod.DynamicSelectManager(runtime, selects.extend).sync_live_entities()
        light_mod.DynamicLightManager(runtime, lights.extend).sync_live_entities()
        sw_mod.DynamicSwitchManager(runtime, switches.extend).sync_live_entities()

        self.assertEqual(btn.entity_category, ent_cat.CONFIG)
        self.assertEqual(len(selects), 1)
        self.assertEqual(selects[0].entity_category, ent_cat.CONFIG)
        self.assertEqual(len(lights), 2)
        self.assertTrue(all(e.entity_category == ent_cat.CONFIG for e in lights))
        self.assertEqual(len(switches), 3)
        self.assertTrue(all(e.entity_category == ent_cat.CONFIG for e in switches))

        # Press sync button
        sent_frames.clear()
        await btn.async_press()
        self.assertEqual(client.state.time_sync_count, 2)
        self.assertEqual(sent_frames[-1][4], 0x08)

        # Select night mode -> must bind slot0 (CMD 0x0A) first, then send op=0xA3!
        sent_frames.clear()
        await selects[0].async_select_option(PANEL_NIGHT_MODE_MAP[PANEL_NIGHT_WHEN_DEVICE_ON])
        self.assertIn(slot0, client._session_bound)
        self.assertEqual(sent_frames[0][4], 0x0A)  # slot0 bind
        self.assertEqual(sent_frames[1][4], 0x10)  # op=0xA3
        self.assertEqual(sent_frames[1][23], 0xA3)
        self.assertEqual(selects[0].current_option, "设备开时显示")

        # Set panel backlight color & indicator color
        sent_frames.clear()
        await lights[0].async_turn_on(rgb_color=(255, 0, 128))
        await lights[1].async_turn_on(rgb_color=(0, 255, 0))
        self.assertEqual(sent_frames[0][23], 0xA4)
        self.assertEqual(sent_frames[1][23], 0xA5)
        self.assertEqual(lights[1].rgb_color, (0, 255, 0))

        # Toggle per-K8pro screen display switch (optimistic + op=0xA1)
        sent_frames.clear()
        await switches[0].async_turn_off()  # show_time = False (wait_ack timeout -> ok)
        self.assertEqual(sent_frames[0][23], 0xA1)
        self.assertEqual(sent_frames[0][24], 0x02)  # OFF
        self.assertEqual(sent_frames[0][25], 0x04)  # TIME
        self.assertIs(switches[0].is_on, False)

        # Read-only mode blocks display rule writes, while time sync button stays allowed
        runtime.read_only = True
        with self.assertRaises(ha_exc):
            await selects[0].async_select_option("始终显示")
        with self.assertRaises(ha_exc):
            await lights[0].async_turn_off()
        with self.assertRaises(ha_exc):
            await switches[0].async_turn_on()
        await btn.async_press()  # clock sync remains safe & allowed


class TestK8ProKeyAndClimateBindings(unittest.IsolatedAsyncioTestCase):
    """Verify K8pro physical button dynamic binding (0x61) & HVAC screen binding (0x62 op=0xA0)."""

    def test_global_ch_table_and_golden_tx_frames(self) -> None:
        from custom_components.thinkhome_p9s.const import (
            HW_TYPE_DIMMER_4CH,
            HW_TYPE_DIMMER_8CH,
            HW_TYPE_P8C,
            HW_TYPE_P9C,
            HW_TYPE_P9C_3P,
            HW_TYPE_RGBW_2CH,
            HW_TYPE_SWITCH_3CH,
            PANEL_CLIMATE_TYPE_AC,
            PANEL_CURTAIN_ACTION_CLOSE,
            PANEL_GESTURE_LONG,
            PANEL_GESTURE_SINGLE,
            PANEL_TARGET_CURTAIN,
            PANEL_TARGET_HA_EVENT,
            PANEL_TARGET_LOCAL_SCENE,
            PANEL_TARGET_SWITCH,
        )
        from custom_components.thinkhome_p9s.protocol import (
            build_cmd10_panel_climate_bind,
            build_cmd10_panel_key_bind,
            build_cmd10_panel_key_learn_cancel,
            build_cmd10_panel_key_learn_start,
            build_cmd10_panel_key_led,
            build_cmd10_panel_key_unbind,
            terminal_to_global_ch,
        )

        # Verify firmware-exact global_ch formulas (FUN_08009cb8 + FUN_0801a60c)
        self.assertEqual(terminal_to_global_ch(HW_TYPE_P8C, 1, 1), 9)
        self.assertEqual(terminal_to_global_ch(HW_TYPE_P8C, 1, 3), 11)
        self.assertEqual(terminal_to_global_ch(HW_TYPE_P8C, 4, 8), 40)
        self.assertEqual(terminal_to_global_ch(HW_TYPE_P9C, 1, 1), 0x63)
        self.assertEqual(terminal_to_global_ch(HW_TYPE_P9C, 8, 1), 0x6A)
        self.assertEqual(terminal_to_global_ch(HW_TYPE_P9C, 26, 1), 0x7C)
        self.assertEqual(terminal_to_global_ch(HW_TYPE_P9C_3P, 1, 1), 0x83)
        self.assertEqual(terminal_to_global_ch(HW_TYPE_DIMMER_4CH, 1, 1), 0x53)
        self.assertEqual(terminal_to_global_ch(HW_TYPE_RGBW_2CH, 1, 1), 0x87)
        self.assertEqual(terminal_to_global_ch(HW_TYPE_DIMMER_8CH, 1, 1), 0x97)
        self.assertEqual(terminal_to_global_ch(HW_TYPE_SWITCH_3CH, 1, 1), 0xB7)
        self.assertIsNone(terminal_to_global_ch(HW_TYPE_P8C, 1, 9))

        host = "001AE10499998888"
        k8 = "101BE203CCCC0001"
        p8c = "081BE101AAAA0001"
        ac = "162BE40DDDDD0001"

        f_sw = build_cmd10_panel_key_bind(0x71, k8, PANEL_TARGET_SWITCH, 0x0B, 0x00, 1, PANEL_GESTURE_SINGLE)
        self.assertEqual(len(f_sw), 31)
        self.assertEqual(f_sw.hex().upper(), "5AA571181000101BE203CCCC0001000000000F61000001100B000101B85BB5")

        f_ev = build_cmd10_panel_key_bind(0x72, k8, PANEL_TARGET_HA_EVENT, 0, 0, 2, PANEL_GESTURE_LONG)
        self.assertEqual(f_ev.hex().upper(), "5AA572181000101BE203CCCC0001000000000F610000013000000203A05BB5")

        f_un = build_cmd10_panel_key_unbind(0x73, k8, 1, PANEL_GESTURE_SINGLE)
        self.assertEqual(f_un.hex().upper(), "5AA573181000101BE203CCCC0001000000000F610000023000000101A25BB5")

        f_ls = build_cmd10_panel_key_learn_start(0x74, p8c, PANEL_TARGET_SWITCH, 3, 0)
        self.assertEqual(f_ls.hex().upper(), "5AA574181000081BE101AAAA0001000000000F610000011003000000115BB5")

        f_lc = build_cmd10_panel_key_learn_cancel(0x75, host)
        self.assertEqual(f_lc.hex().upper(), "5AA575181000001AE10499998888000000000F6100000430000000000A5BB5")

        f_led = build_cmd10_panel_key_led(0x76, k8, 2, True)
        self.assertEqual(len(f_led), 34)
        self.assertEqual(f_led.hex().upper(), "5AA5761B1000101BE203CCCC0001000000000F610003020100000000000001CF5BB5")

        f_cl = build_cmd10_panel_climate_bind(0x77, k8, PANEL_CLIMATE_TYPE_AC, ac, 2, bind=True)
        self.assertEqual(len(f_cl), 39)
        self.assertEqual(
            f_cl.hex().upper(),
            "5AA577201000101BE203CCCC0001000000000F62000001A00101162BE40DDDDD00010200435BB5",
        )

        # Curtain + Local scene validation
        f_cur = build_cmd10_panel_key_bind(0x78, k8, PANEL_TARGET_CURTAIN, 2, PANEL_CURTAIN_ACTION_CLOSE, 3, 1)
        self.assertEqual(f_cur[23:28], bytes([0x20, 2, 3, 3, 1]))
        f_sc = build_cmd10_panel_key_bind(0x79, k8, PANEL_TARGET_LOCAL_SCENE, 5, 0, 4, 2)
        self.assertEqual(f_sc[23:28], bytes([0x60, 5, 0, 4, 2]))

    def test_rx_decode_key_bind_led_virtual_press_and_climate_bind(self) -> None:
        from custom_components.thinkhome_p9s.const import (
            HW_TYPE_P8C,
            PANEL_CLIMATE_TYPE_AC,
            PANEL_GESTURE_LONG,
            PANEL_GESTURE_SINGLE,
            PANEL_TARGET_SWITCH,
        )

        parser = StreamParser5A()
        store = P9SStateStore()
        k8 = "101BE203CCCC0001"
        p8c = "081BE101AAAA0001"
        ac = "162BE40DDDDD0001"
        host = "001AE10499998888"

        t_p8c = store._ensure_discovered(p8c)
        t_p8c.hw_type = HW_TYPE_P8C
        t_p8c.physical_num = 1

        # 1. Learning completion ACK: sub=0x1F fam=0x61 body=00 00 01 10 0B 00 01 01
        store.panel_learning_active = True
        store.panel_learning_target = {"target_tid": p8c, "target_channel": 3, "label": "客厅主灯"}
        f1 = build_5a(1, 0x90, bytes.fromhex(k8 + "FFFE011F61000001100B000101"))
        evs = store.apply_frame(parser.feed(f1)[0])
        self.assertEqual(evs[0]["type"], "panel_key_bind")
        self.assertTrue(evs[0]["learned"])
        self.assertFalse(store.panel_learning_active)
        kb = store.panel_key_bindings[(k8, 1, PANEL_GESTURE_SINGLE)]
        self.assertEqual(kb.target_type, PANEL_TARGET_SWITCH)
        self.assertEqual(kb.target_arg1, 0x0B)
        self.assertEqual(kb.target_tid, p8c)
        self.assertEqual(kb.target_channel, 3)
        self.assertEqual(kb.label, "客厅主灯")

        # 2. LED ACK (body[:2] == 00 03 -> must NOT be dropped by 00 00 guard!)
        f2 = build_5a(2, 0x90, bytes.fromhex(k8 + "FFFE011F610003020100000000000001"))
        evs = store.apply_frame(parser.feed(f2)[0])
        self.assertEqual(evs[0]["type"], "panel_key_led")
        self.assertIs(store.panel_key_leds[(k8, 2)], True)

        # 3. Virtual HA button press: sub=0x81 fam=0x61 body=00 00 02 00 00 00 03 00
        f3 = build_5a(3, 0x90, bytes.fromhex(k8 + "FFFE0181610000020000000300"))
        evs = store.apply_frame(parser.feed(f3)[0])
        self.assertEqual(evs[0]["type"], "panel_button_press")
        self.assertEqual(evs[0]["key_num"], 2)
        self.assertEqual(evs[0]["gesture"], PANEL_GESTURE_LONG)
        self.assertEqual(evs[0]["gesture_name"], "long")
        self.assertEqual(store.last_panel_button_event["key_num"], 2)

        # 4. Climate screen bind ACK: sub=0x1F fam=0x62 op=0xA0
        f4 = build_5a(4, 0x90, bytes.fromhex(k8 + "FFFE011F62000001A00101" + ac + "0200"))
        evs = store.apply_frame(parser.feed(f4)[0])
        self.assertEqual(evs[0]["type"], "panel_climate_bind")
        cb = store.panel_climate_bindings[(k8, PANEL_CLIMATE_TYPE_AC)]
        self.assertTrue(cb.bound)
        self.assertEqual(cb.target_tid, ac)
        self.assertEqual(cb.route, 2)

        # 5. Export & reload persistence round-trip
        dumped = store.export_panel_bindings()
        store2 = P9SStateStore()
        store2.load_panel_bindings(dumped)
        self.assertIn((k8, 1, 1), store2.panel_key_bindings)
        self.assertEqual(store2.panel_key_bindings[(k8, 1, 1)].label, "客厅主灯")
        self.assertEqual(store2.panel_climate_bindings[(k8, 1)].route, 2)

        # 6. Unbind ACK + cancel learn ACK + ensure zero raw_devices pollution
        f5 = build_5a(5, 0x90, bytes.fromhex(k8 + "FFFE011F610000023000000101"))
        store.apply_frame(parser.feed(f5)[0])
        self.assertNotIn((k8, 1, 1), store.panel_key_bindings)
        store.panel_learning_active = True
        f6 = build_5a(6, 0x90, bytes.fromhex(host + "FFFE011F610000043000000000"))
        store.apply_frame(parser.feed(f6)[0])
        self.assertFalse(store.panel_learning_active)
        self.assertEqual(len(store.raw_devices), 0)

    async def test_client_panel_binding_flows_sensor_and_events(self) -> None:
        from custom_components.thinkhome_p9s.const import (
            HW_TYPE_K8PRO,
            HW_TYPE_P8C,
            HW_TYPE_P9S,
            PANEL_CLIMATE_TYPE_FLOOR,
            PANEL_GESTURE_DOUBLE,
            PANEL_TARGET_HA_EVENT,
            PANEL_TARGET_SWITCH,
        )

        pkg = importlib.import_module("custom_components.thinkhome_p9s")
        sensor_mod = importlib.import_module("custom_components.thinkhome_p9s.sensor")
        ent_cat = sys.modules["homeassistant.helpers.entity"].EntityCategory

        coord = "001AC10499998888"
        host = "001AE10499998888"
        k8 = "101BE203CCCC0001"
        p8c = "081BE101AAAA0001"
        dn = "162BE504EEEE0001"

        client = P9SClient("192.168.1.99", 3030)
        client.state.connected = True
        client.state.ready = True
        client.state.coord_id = coord
        client.state.host_tid = host
        sent: list[bytes] = []

        class _DummyWriter:
            def is_closing(self) -> bool:
                return False

        client._writer = _DummyWriter()  # type: ignore[assignment]

        async def _capture(raw: bytes) -> None:
            sent.append(raw)

        client._send_raw = _capture  # type: ignore[method-assign]
        t_host = client.state._ensure_discovered(host)
        t_host.hw_type = HW_TYPE_P9S
        t_k8 = client.state._ensure_discovered(k8)
        t_k8.hw_type = HW_TYPE_K8PRO
        t_k8.physical_num = 1
        t_p8c = client.state._ensure_discovered(p8c)
        t_p8c.hw_type = HW_TYPE_P8C
        t_p8c.physical_num = 1
        client._session_bound.update({k8, p8c})

        received_events: list[dict] = []
        client.add_event_listener(received_events.append)

        # Direct bind switch auto-resolves P8C phy=1 ch=4 -> global_ch=12 (0x0C)
        await client.async_bind_panel_key(
            k8, 3, PANEL_TARGET_SWITCH, target_tid=p8c, channel=4, label="餐吊灯", wait_ack=False
        )
        self.assertEqual(sent[-1][19], 0x61)
        self.assertEqual(sent[-1][22:28], bytes([0x01, 0x10, 0x0C, 0x00, 0x03, 0x01]))

        # Start learning for HA event -> auto-binds slot0 host_tid first, then sends fam=0x61
        sent.clear()
        await client.async_start_panel_key_learning(PANEL_TARGET_HA_EVENT, label="回家模式")
        self.assertIn(host, client._session_bound)
        self.assertEqual(sent[0][4], 0x0A)
        self.assertEqual(sent[1][19], 0x61)
        self.assertEqual(sent[1][22:28], bytes([0x01, 0x30, 0x00, 0x00, 0x00, 0x00]))
        self.assertTrue(client.state.panel_learning_active)

        # Cancel learning -> op=0x04 on host_tid
        await client.async_cancel_panel_key_learning(wait_ack=False)
        self.assertEqual(sent[-1][22:28], bytes([0x04, 0x30, 0x00, 0x00, 0x00, 0x00]))
        self.assertFalse(client.state.panel_learning_active)

        # Set key LED + bind floor heat screen
        await client.async_set_panel_key_led(k8, 3, True, wait_ack=False)
        self.assertEqual(sent[-1][21], 0x03)
        self.assertEqual(sent[-1][30], 0x01)
        await client.async_bind_panel_climate(k8, PANEL_CLIMATE_TYPE_FLOOR, dn, route=1, wait_ack=False)
        self.assertEqual(sent[-1][19], 0x62)
        self.assertEqual(sent[-1][23], 0xA0)

        # Simulate virtual button press -> fires event listener
        parser = StreamParser5A()
        press_fr = build_5a(9, 0x90, bytes.fromhex(k8 + "FFFE0181610000030000000200"))
        await client._handle_frame(parser.feed(press_fr)[0])
        self.assertTrue(
            any(
                e.get("type") == "panel_button_press"
                and e.get("key_num") == 3
                and e.get("gesture") == PANEL_GESTURE_DOUBLE
                for e in received_events
            )
        )

        # Diagnostic sensor reflects 1 key binding + 1 climate binding = 2
        runtime = pkg.ThinkHomeRuntime(client=client, coord_id=coord, read_only=False)
        sensors: list = []
        sensor_mod.DynamicSensorManager(runtime, sensors.extend).sync_live_entities()
        bind_sensor = next(e for e in sensors if e._spec.key == "panel_bindings")
        self.assertEqual(bind_sensor.entity_category, ent_cat.DIAGNOSTIC)
        self.assertEqual(bind_sensor.native_value, 2)
        attrs = bind_sensor.extra_state_attributes
        self.assertEqual(len(attrs["key_bindings"]), 1)
        self.assertEqual(len(attrs["climate_bindings"]), 1)
        self.assertEqual(attrs["last_button_press"]["gesture_name"], "double")


class TestDiagnosticsDebugLoggingAndCompat(unittest.IsolatedAsyncioTestCase):
    """Verify v0.7.1 YAML validity, diagnostics redaction, DEBUG frame logs, 0x32 0x21..0x27 & AC filter."""

    def test_services_yaml_has_only_string_keys(self) -> None:
        svc_path = COMP_DIR / "services.yaml"
        raw_text = svc_path.read_text(encoding="utf-8")
        try:
            import yaml  # type: ignore
        except ImportError:
            yaml = None

        if yaml is not None:
            data = yaml.safe_load(raw_text)
            self.assertIsInstance(data, dict)
            self.assertIn("set_panel_key_led", data)
            for svc_name, svc_cfg in data.items():
                self.assertIsInstance(svc_name, str, f"Service key {svc_name!r} is not str")
                fields = (svc_cfg or {}).get("fields") or {}
                for field_name in fields:
                    self.assertIsInstance(
                        field_name,
                        str,
                        f"Field key {field_name!r} in service {svc_name} parsed as non-str (YAML 1.1 boolean?)",
                    )
            self.assertIn("on", data["set_panel_key_led"]["fields"])
        else:
            # Pure-stdlib fallback: guard against unquoted YAML 1.1 boolean keys under fields:
            import re

            self.assertNotRegex(raw_text, re.compile(r"^\s+(?:on|off|yes|no|true|false):\s*$", re.MULTILINE | re.IGNORECASE))
            self.assertIn('"on":', raw_text)

    def test_env_sensor_0x32_extended_routes_and_relaxed_ac_filter(self) -> None:
        store = P9SStateStore()
        parser = StreamParser5A()

        # Synthetic 8-in-1 env monitor HW_0x001D reporting 0x32 on multi-sensor routes 0x21..0x27 & 0x31 PIR
        panel_tid = "081BE303DDDD001D"
        store.apply_frame(
            parser.feed(
                build_5a(
                    1,
                    0x07,
                    bytes.fromhex(panel_tid) + bytes((0x00, 0x05, 0x06, 0x00, 0x1D, 1, 1, 5, 1)),
                )
            )[0]
        )
        term_1d = store.discovered_terminals[panel_tid]
        self.assertEqual(term_1d.product, "ENV-8IN1")
        self.assertIn("8合1环境监测器", term_1d.default_device_name)

        for rt, attr in (
            (0x21, bytes((0x00, 23, 50, 0x00))),  # 23.5 C
            (0x22, bytes((0x00, 51, 20, 0x00))),  # 51.2 %
            (0x23, bytes((0x00, 1, 80, 0x00))),   # 180 lux
            (0x24, bytes((0x00, 0, 22, 0x00))),   # 22 PM2.5
            (0x25, bytes((0x00, 5, 40, 0x00))),   # 540 CO2
            (0x26, bytes((0x00, 0, 6, 0x00))),    # 6 VOC
            (0x27, bytes((0x00, 0x1F, 0, 0x00))), # 31 dB noise (single-byte attr[1], NOT 3100 HCHO!)
        ):
            body = bytes((0x00, 0x00, rt)) + attr
            f = parser.feed(
                build_5a(2, 0x90, bytes.fromhex(panel_tid) + b"\xff\xfe\x01\x81\x32" + body)
            )[0]
            store.apply_frame(f)

        env = store.env_sensors[panel_tid]
        self.assertAlmostEqual(env.temp_c, 23.5)
        self.assertAlmostEqual(env.humidity_pct, 51.2)
        self.assertEqual(env.illuminance_lux, 180)
        self.assertEqual(env.pm25, 22)
        self.assertEqual(env.co2, 540)
        self.assertEqual(env.voc, 6)
        self.assertEqual(env.noise_db, 31)
        self.assertIsNone(env.hcho)

        # Mirror route 0x47 also updates noise_db (single byte)
        f_47 = parser.feed(
            build_5a(2, 0x90, bytes.fromhex(panel_tid) + b"\xff\xfe\x01\x81\x32\x00\x00\x47\x00\x28\x00\x00")
        )[0]
        store.apply_frame(f_47)
        self.assertEqual(store.env_sensors[panel_tid].noise_db, 40)

        # PIR motion on family 0x31 route 25 (0x19)
        f_pir = parser.feed(
            build_5a(2, 0x90, bytes.fromhex(panel_tid) + b"\xff\xfe\x01\x81\x31\x00\x00\x19\x00\x00\x00\x01")
        )[0]
        store.apply_frame(f_pir)

        # Verify sensor.py creates noise_db (dB) and binary_sensor.py creates MOTION sensor for 0x001D
        from custom_components.thinkhome_p9s import ThinkHomeRuntime
        from custom_components.thinkhome_p9s.binary_sensor import DynamicReadOnlyTerminalManager
        from custom_components.thinkhome_p9s.sensor import DynamicSensorManager
        from homeassistant.components.binary_sensor import BinarySensorDeviceClass
        from homeassistant.components.sensor import SensorDeviceClass

        client = P9SClient("192.0.2.10", 3030)
        client.state = store
        runtime = ThinkHomeRuntime(client=client, coord_id="001AC10499998888", read_only=False)

        sens_added: list = []
        DynamicSensorManager(runtime, sens_added.extend).sync_live_entities()
        noise_ents = [e for e in sens_added if e._spec.key == "noise_db"]
        self.assertEqual(len(noise_ents), 1)
        self.assertEqual(noise_ents[0].native_value, 40)
        self.assertEqual(noise_ents[0]._attr_native_unit_of_measurement, "dB")
        self.assertEqual(noise_ents[0]._attr_device_class, SensorDeviceClass.SOUND_PRESSURE)
        self.assertFalse(any(e._spec.key == "hcho" for e in sens_added))

        bs_added: list = []
        DynamicReadOnlyTerminalManager(runtime, bs_added.extend).sync_live_entities()
        pir_ents = [e for e in bs_added if e._zone == 25]
        self.assertEqual(len(pir_ents), 1)
        self.assertEqual(pir_ents[0]._attr_device_class, BinarySensorDeviceClass.MOTION)
        self.assertEqual(pir_ents[0]._attr_name, "人体移动感应")
        self.assertTrue(pir_ents[0].is_on)

        # Verify diagnostic sample caches recorded CMD 0x07 & CMD 0x90
        self.assertIn((panel_tid, 5), store.cmd07_samples)
        self.assertIn((panel_tid, 0x81, 0x32, 0x21), store.cmd90_samples)
        self.assertGreaterEqual(len(store.recent_frames), 9)

        # Verify climate.py accepts AC zones reporting non-zero mode even when room/target temp=0 & online=False,
        # while still rejecting all-zero phantom slots
        from custom_components.thinkhome_p9s.climate import DynamicClimateManager

        ac_tid = "162BE40DEEEE0001"
        # Phantom slot (route 1): online=False, power_on=False, mode=0, room_temp=0
        for op, val in ((0x01, 0), (0x10, 0), (0x20, 0), (0x60, 0)):
            f = parser.feed(
                build_5a(
                    3,
                    0x90,
                    bytes.fromhex(ac_tid) + b"\xff\xfe\x01\x81\x15\x00\x00\x01\x00\x00" + bytes((op, val)),
                )
            )[0]
            store.apply_frame(f)
        # Real Mitsubishi-like slot (route 2): currently OFF, online=False, temp=0, but mode=2 (cool)
        for op, val in ((0x01, 0), (0x10, 0), (0x20, 2)):
            f = parser.feed(
                build_5a(
                    4,
                    0x90,
                    bytes.fromhex(ac_tid) + b"\xff\xfe\x01\x81\x15\x00\x00\x02\x00\x00" + bytes((op, val)),
                )
            )[0]
            store.apply_frame(f)

        added: list = []
        mgr = DynamicClimateManager(runtime, added.extend)
        mgr.sync_live_entities()
        self.assertEqual(len(added), 1)
        self.assertEqual(added[0]._route, 2)

    def test_climate_dual_version_ha_compat_legacy_and_native(self) -> None:
        """Verify climate.py works on both HA < 2026.11 (2025.8.3) and HA >= 2026.11 with zero warnings."""
        import homeassistant.components.climate as ha_clim
        from homeassistant.helpers.entity import Entity
        from custom_components.thinkhome_p9s import ThinkHomeRuntime
        import custom_components.thinkhome_p9s.climate as clim_mod
        from custom_components.thinkhome_p9s.protocol import ClimateZoneState

        orig_climate_cls = ha_clim.ClimateEntity
        client = P9SClient("192.0.2.20", 3030)
        ac_tid = "162BE40DEEEE0004"
        dn_tid = "162BE504EEEE0001"
        client.state.ac_zones[(ac_tid, 4)] = ClimateZoneState(
            power_on=True, mode=2, target_temp_c=25.0, room_temp_c=23.0, fan_speed=3
        )
        client.state.floor_zones[(dn_tid, 1)] = ClimateZoneState(
            power_on=True, target_temp_c=22.5, room_temp_c=21.0
        )
        runtime = ThinkHomeRuntime(client=client, coord_id="001AC10499998888", read_only=False)

        try:
            # 1. Simulate HA < 2026.11 (e.g. 2025.8.3): ClimateEntity only has temperature_unit
            class LegacyClimateEntity(Entity):
                @property
                def temperature_unit(self):
                    return self._attr_temperature_unit

            ha_clim.ClimateEntity = LegacyClimateEntity
            importlib.reload(clim_mod)
            self.assertFalse(clim_mod._CLIMATE_USES_NATIVE_TEMP)

            ac_legacy = clim_mod.ThinkHomeACZone(runtime, ac_tid, 4)
            dn_legacy = clim_mod.ThinkHomeFloorHeatZone(runtime, dn_tid, 1)
            self.assertEqual(ac_legacy.temperature_unit, "°C")
            self.assertAlmostEqual(ac_legacy.current_temperature, 23.0)
            self.assertAlmostEqual(ac_legacy.target_temperature, 25.0)
            self.assertFalse(hasattr(ac_legacy, "_attr_native_temperature_unit"))
            self.assertEqual(dn_legacy.temperature_unit, "°C")
            self.assertAlmostEqual(dn_legacy.current_temperature, 21.0)
            self.assertAlmostEqual(dn_legacy.target_temperature, 22.5)

            # 2. Simulate HA >= 2026.11: ClimateEntity has native_temperature_unit
            class ModernClimateEntity(Entity):
                @property
                def native_temperature_unit(self):
                    return self._attr_native_temperature_unit

            ha_clim.ClimateEntity = ModernClimateEntity
            importlib.reload(clim_mod)
            self.assertTrue(clim_mod._CLIMATE_USES_NATIVE_TEMP)

            ac_mod = clim_mod.ThinkHomeACZone(runtime, ac_tid, 4)
            dn_mod = clim_mod.ThinkHomeFloorHeatZone(runtime, dn_tid, 1)
            self.assertEqual(ac_mod.native_temperature_unit, "°C")
            self.assertAlmostEqual(ac_mod.native_current_temperature, 23.0)
            self.assertAlmostEqual(ac_mod.native_target_temperature, 25.0)
            self.assertFalse(hasattr(ac_mod, "_attr_temperature_unit"))
            self.assertEqual(dn_mod.native_temperature_unit, "°C")
            self.assertAlmostEqual(dn_mod.native_current_temperature, 21.0)
            self.assertAlmostEqual(dn_mod.native_target_temperature, 22.5)
        finally:
            ha_clim.ClimateEntity = orig_climate_cls
            importlib.reload(clim_mod)

    async def test_diagnostics_export_redaction_and_debug_frame_logging(self) -> None:
        import logging
        from custom_components.thinkhome_p9s import ThinkHomeRuntime
        from custom_components.thinkhome_p9s.diagnostics import async_get_config_entry_diagnostics

        coord = "001AC10499998888"
        ac_tid = "162BE40DEEEE0001"
        panel_tid = "101BE203DDDD001D"

        client = P9SClient("192.0.2.55", 3030, expected_coord_id=coord)
        client.state.coord_id = coord
        client.state.mac = "AA:BB:CC:11:22:33"
        client.state.fw_version = "1.29.1"
        parser = StreamParser5A()

        f_07 = parser.feed(
            build_5a(
                1,
                0x07,
                bytes.fromhex(panel_tid) + bytes((0x00, 0x05, 0x06, 0x00, 0x1D, 1, 0, 4, 2)),
            )
        )[0]
        f_90 = parser.feed(
            build_5a(
                2,
                0x90,
                bytes.fromhex(ac_tid) + b"\xff\xfe\x01\x81\x15\x00\x00\x01\x00\x00\x01\x00",
            )
        )[0]

        with self.assertLogs("custom_components.thinkhome_p9s.client", level=logging.DEBUG) as cm:
            await client._handle_frame(f_07)
            await client._handle_frame(f_90)
        joined_logs = "\n".join(cm.output)
        self.assertIn("P9S RX cmd=0x07", joined_logs)
        self.assertIn("P9S RX cmd=0x90", joined_logs)
        self.assertIn("fam=0x15", joined_logs)

        hass = types.SimpleNamespace(data={})
        entry = types.SimpleNamespace(entry_id="diag-entry-1", options={"read_only": False})
        runtime = ThinkHomeRuntime(client=client, coord_id=coord, read_only=False)
        hass.data.setdefault("thinkhome_p9s", {})[entry.entry_id] = runtime

        diag = await async_get_config_entry_diagnostics(hass, entry)
        self.assertEqual(diag["gateway"]["host_masked"], "x.x.x.55")
        self.assertEqual(diag["gateway"]["mac_masked"], "AA:BB:XX:XX:XX:33")
        self.assertEqual(diag["gateway"]["coord_id"], "001A****8888")
        # Full sensitive values must not appear in diagnostics payload
        raw_str = str(diag)
        self.assertNotIn("192.0.2.55", raw_str)
        self.assertNotIn("AA:BB:CC:11:22:33", raw_str)
        self.assertNotIn(panel_tid, raw_str)
        self.assertNotIn(ac_tid, raw_str)
        # Masked correlation IDs + protocol details must be present
        self.assertTrue(any(t["hw_type"] == "0x001D" and t["tid"] == "101B****001D" for t in diag["terminals"]))
        self.assertTrue(any(z["tid"] == "162B****0001" and z["passes_entity_filter"] is False for z in diag["ac_zones"]))
        self.assertTrue(any(s["tid"] == "162B****0001" and s["family"] == "0x15" for s in diag["cmd90_samples"]))
        self.assertTrue(any(s["tid"] == "101B****001D" and s["subtype"] == 5 for s in diag["cmd07_samples"]))


if __name__ == "__main__":
    unittest.main()
