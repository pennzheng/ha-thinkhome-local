"""Automated unit & offline E2E test suite for ThinkHome P9S Local (v0.7.6b1).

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
    from datetime import datetime
    mkmod("homeassistant.util").dt = types.SimpleNamespace(now=datetime.now)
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

    ha_number = mkmod("homeassistant.components.number")

    class NumberMode(str, Enum):
        SLIDER = "slider"

    class NumberEntity(Entity):
        pass

    ha_number.NumberMode = NumberMode
    ha_number.NumberEntity = NumberEntity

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
    build_cmd06_heartbeat_ack,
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
        self.heartbeat_frames: list[bytes] = []
        self.login_count = 0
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
                    if int.from_bytes(frame.raw[2:4], "big") != len(frame.raw) - 7:
                        raise AssertionError("client sent a nonzero high length byte")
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
                        self.login_count += 1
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
                    elif ((frame.cmd == 0x16 and frame.data in (b"", b"\xe9"))
                          or frame.raw == bytes.fromhex("5AA5000106F95BB5")):
                        self.heartbeat_frames.append(frame.raw)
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
        self.assertEqual(build_cmd16_heartbeat_ack(8, short=True).hex(), "5aa5080116e95bb5")
        self.assertEqual(build_cmd06_heartbeat_ack(8).hex(), "5aa5080206f9005bb5")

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

    @staticmethod
    async def _wait_until(predicate, timeout=4):
        async with asyncio.timeout(timeout):
            while not predicate():
                await asyncio.sleep(0.005)

    async def _connected_client(self):
        client = P9SClient(
            "192.0.2.44", expected_coord_id=self.gateway_coord, connection_factory=self.mock.connect,
            post_login_wait=0.03, bind_interval=0.01, reconnect_delays=(0.04,),
            discovery_window=0.04,
        )
        self.addAsyncCleanup(client.stop)
        await client.start()
        await self._wait_until(lambda: client.state.ready and self.mock.discovery_closed_cleanly, timeout=3)
        return client

    async def test_auth_coalesced_heartbeat_is_not_discarded(self):
        from unittest.mock import AsyncMock

        coord = bytes.fromhex(self.gateway_coord)
        client = P9SClient("192.0.2.44", expected_coord_id=self.gateway_coord)
        client._send_raw = AsyncMock()
        reader = asyncio.StreamReader()
        beat = build_5a(0, 4, coord)
        reader.feed_data(build_5a(0, 3, coord + b"\x02\x75") + beat)
        self.assertTrue(await client._pump_for(reader, StreamParser5A(), 1, stop_on_cmd=3))
        self.assertEqual(client.state.heartbeat_count, 1)
        client._send_raw.assert_awaited_once_with(build_cmd16_heartbeat_ack(0))

    async def test_auth_ignores_unverified_and_wrong_gateway_heartbeats(self):
        from unittest.mock import AsyncMock

        client = P9SClient("192.0.2.44", expected_coord_id=self.gateway_coord)
        client._send_raw = AsyncMock()
        reader = asyncio.StreamReader()
        other = bytes.fromhex("FFFFFFFFFFFFFFFF")
        beat = build_5a(0, 4, other)
        reader.feed_data(beat + build_5a(0, 3, other + b"\x02\x75") + beat)
        await client._pump_for(reader, StreamParser5A(), 1, stop_on_cmd=3)
        client._send_raw.assert_not_awaited()
        self.assertEqual(client.state.heartbeat_count, 0)

    async def test_legacy_heartbeat_setting_ignored_and_session_diagnostics(self):
        from custom_components.thinkhome_p9s import DOMAIN, ThinkHomeRuntime, _async_update_listener
        from custom_components.thinkhome_p9s.diagnostics import build_diagnostics_payload

        client = await self._connected_client()
        runtime = ThinkHomeRuntime(client, self.gateway_coord)
        hass = types.SimpleNamespace(data={DOMAIN: {"test": runtime}})
        entry = types.SimpleNamespace(entry_id="test", options={})
        writer = self.mock._writers[0]
        beat = build_5a(0, 4, bytes.fromhex(self.gateway_coord))
        for i, short in enumerate([False, True, False], 1):
            entry.options["short_heartbeat"] = short
            await _async_update_listener(hass, entry)
            writer.write(beat[:3])
            await writer.drain()
            await asyncio.sleep(0)
            writer.write(beat[3:] + beat)
            await writer.drain()
            await self._wait_until(lambda: self.mock.hb_acks_received >= i * 2, timeout=1)
            for frame in self.mock.heartbeat_frames[-2:]:
                self.assertEqual(frame, build_cmd16_heartbeat_ack(frame[2]))
        self.assertEqual(self.mock.connections_accepted, 1)
        self.assertFalse(self.mock.cmd10_received)
        diag = build_diagnostics_payload(runtime, entry)["gateway"]["heartbeat_sessions"]
        self.assertFalse(diag["short_heartbeat"])
        current = diag["current"]
        self.assertEqual(current["heartbeat_rx"], 6)
        self.assertEqual(current["normal_writes"], 6)
        self.assertEqual(current["short_writes"], 0)
        self.assertIsNotNone(current["discovery_closed_s"])
        self.assertIsNone(current["last_clock_write_s"])
        self.assertNotIn(self.gateway_coord, str(diag))
        await client.async_trigger_rescan()
        await self._wait_until(lambda: self.mock.connections_accepted >= 2 and client.state.ready, timeout=2)
        diag = client.heartbeat_diagnostics()
        self.assertEqual(diag["current"]["heartbeat_rx"], 0)
        self.assertEqual(diag["recent"][-1]["result"], "rescan")
        self.assertEqual(diag["recent"][-1]["heartbeat_rx"], 6)

    async def test_adaptive_heartbeat_across_real_session_boundaries(self):
        from unittest.mock import patch
        from custom_components.thinkhome_p9s import client as mod

        client = P9SClient(
            "192.0.2.44", expected_coord_id=self.gateway_coord, connection_factory=self.mock.connect,
            post_login_wait=0.01, bind_interval=0.001, reconnect_delays=(0.02,),
            discovery_window=0.02, read_timeout=0.25,
        )
        events = []
        client.add_event_listener(events.append)
        beat = build_5a(0, 4, bytes.fromhex(self.gateway_coord))

        # Only advance measurement timestamps. The socket timeouts run on asyncio.
        with patch.object(mod, "monotonic", return_value=1000.0) as clock:
            await client.start()
            try:
                for n in range(3):
                    await self._wait_until(
                        lambda: self.mock.connections_accepted == n + 1 and client.state.ready
                        and client.heartbeat_diagnostics()["current"]["discovery_closed_s"] is not None
                    )
                    self.assertEqual(client.heartbeat_diagnostics()["mode"], "trial" if n == 2 else "normal")
                    base = clock.return_value
                    writer = self.mock._writers[-1]
                    for offset in ([20, 40, 65] if n < 2 else [20, 40, 65, 85, 105, 125]):
                        clock.return_value = base + offset
                        count = self.mock.hb_acks_received
                        writer.write(beat)
                        await writer.drain()
                        await self._wait_until(lambda: self.mock.hb_acks_received > count)
                        frame = self.mock.heartbeat_frames[-1]
                        self.assertEqual(frame, build_cmd16_heartbeat_ack(frame[2], short=n == 2))
                        if n == 2 and offset < 125:
                            self.assertEqual(client.heartbeat_diagnostics()["mode"], "trial")
                    clock.return_value += 48
                self.assertEqual(self.mock.hb_acks_received, 12)
                self.assertEqual(client.heartbeat_diagnostics()["mode"], "short")
                self.assertEqual([e for e in events if e["type"] == "heartbeat_preference"],
                                 [{"type": "heartbeat_preference", "short": True}])
                self.assertEqual(self.mock.connections_accepted, 3)
                self.assertFalse(self.mock.cmd10_received)
                await client.async_trigger_rescan()
                await self._wait_until(lambda: self.mock.connections_accepted == 4 and client.state.ready)
                self.assertEqual(client.heartbeat_diagnostics()["current"]["initial_mode"], "short")
            finally:
                await client.stop()

    async def test_cmd06_after_repeated_three_beat_timeouts(self):
        from unittest.mock import patch
        from custom_components.thinkhome_p9s import client as mod

        client = P9SClient(
            "192.0.2.44", expected_coord_id=self.gateway_coord, connection_factory=self.mock.connect,
            post_login_wait=0.01, bind_interval=0.001, reconnect_delays=(0.02,),
            discovery_window=0.02, read_timeout=0.30,
        )
        beat = build_5a(0, 4, bytes.fromhex(self.gateway_coord))
        events = []
        client.add_event_listener(events.append)

        with patch.object(mod, "monotonic", return_value=1000.0) as clock:
            await client.start()
            try:
                count = 0
                for n, mode in enumerate(("normal", "normal", "trial", "cmd06_trial"), 1):
                    await self._wait_until(
                        lambda: self.mock.connections_accepted == n and client.state.ready
                        and client.heartbeat_diagnostics()["current"]["discovery_closed_s"] is not None
                    )
                    self.assertEqual(client.heartbeat_diagnostics()["mode"], mode)
                    writer = self.mock._writers[-1]
                    base = clock.return_value
                    for offset in ([20, 40, 65] if n < 4 else [20, 40, 65, 85, 105, 125, 145]):
                        clock.return_value = base + offset
                        writer.write(beat)
                        await writer.drain()
                        count += 1
                        await self._wait_until(lambda: self.mock.hb_acks_received >= count)
                        frame = self.mock.heartbeat_frames[-1]
                        expected = (bytes.fromhex("5AA5000106F95BB5") if n == 4 else
                                    build_cmd16_heartbeat_ack(frame[2], short=n == 3))
                        self.assertEqual(frame, expected)
                        if n == 4:
                            self.assertEqual(client.heartbeat_diagnostics()["mode"],
                                             "cmd06" if offset >= 125 else "cmd06_trial")
                    if n < 4:
                        clock.return_value += 48
                self.assertIn(self.tid_ac, self.mock.present)
                writer.write(build_5a(0, 0x90, bytes.fromhex(self.tid_ac + "FFFE01811500000200006019")))
                await writer.drain()
                await self._wait_until(lambda: client.state.ac_zones[(self.tid_ac, 2)].room_temp_c == 25)
                diag = client.heartbeat_diagnostics()
                self.assertFalse(diag["short_heartbeat"])
                self.assertEqual(diag["current"]["cmd06_writes"], 7)
                self.assertEqual(diag["current"]["last_ac_status_s"], 145)
                self.assertEqual(self.mock.hb_acks_received, 16)
                self.assertEqual(self.mock.login_count, 4)
                self.assertFalse(self.mock.cmd10_received)
                self.assertFalse([e for e in events if e["type"] == "heartbeat_preference"])
                clock.return_value += 48
                await self._wait_until(lambda: client.heartbeat_diagnostics()["mode"] == "normal")
                self.assertEqual(client.heartbeat_diagnostics()["cooldown_s"], 1800)
            finally:
                await client.stop()

    async def test_adaptive_heartbeat_filters_and_cooldown(self):
        from dataclasses import replace
        from unittest.mock import patch
        from custom_components.thinkhome_p9s import client as mod

        stall = mod._HeartbeatSession(
            started=0, ready=1, received=3, normal_writes=3, first_beat=21, last_beat=66,
            last_rx=66, closed_discovery=46, outcome="read_timeout",
        )
        client = P9SClient("192.0.2.1")
        other = P9SClient("192.0.2.2")
        finish = client._finish_heartbeat_session
        for change in ({"outcome": "ConnectionResetError"}, {"outcome": "control_reconnect"},
                       {"outcome": "rescan"}, {"outcome": "peer_closed"}, {"last_clock": 45},
                       {"last_rx": 88}, {"ignored": 1}, {"received": 4}, {"normal_writes": 2},
                       {"closed_discovery": None}, {"ready": None}, {"first_beat": 65}):
            finish(stall)
            finish(replace(stall, **change))
            self.assertEqual(client.heartbeat_diagnostics()["mode"], "normal", change)
            self.assertEqual(client.heartbeat_diagnostics()["consecutive_stalls"], 0, change)
        with patch.object(mod, "monotonic", return_value=5000) as clock:
            finish(stall)
            finish(stall)
            self.assertEqual(client.heartbeat_diagnostics()["mode"], "trial")
            self.assertEqual(other.heartbeat_diagnostics()["mode"], "normal")
            trial = replace(stall, mode="trial", normal_writes=0, short_writes=3)
            finish(replace(trial, outcome="rescan"))
            self.assertEqual(client.heartbeat_diagnostics()["mode"], "trial")
            finish(trial)
            self.assertEqual(client.heartbeat_diagnostics()["mode"], "cmd06_trial")
            finish(replace(trial, mode="cmd06_trial", short_writes=0, cmd06_writes=3))
            self.assertEqual(client.heartbeat_diagnostics()["cooldown_s"], 1800)
            finish(stall)
            finish(stall)
            self.assertEqual(client.heartbeat_diagnostics()["mode"], "normal")
            clock.return_value += 1801
            finish(stall)
            finish(stall)
            self.assertEqual(client.heartbeat_diagnostics()["mode"], "trial")
            finish(replace(trial, outcome="ConnectionResetError"))
            self.assertEqual(client.heartbeat_diagnostics()["mode"], "normal")

    async def test_learned_heartbeat_survives_reload_only_for_same_gateway(self):
        from unittest.mock import AsyncMock, patch
        from custom_components import thinkhome_p9s as pkg
        from custom_components.thinkhome_p9s.config_flow import ThinkHomeP9SOptionsFlow

        updates = []

        def update(entry, *, data):
            updates.append(data)
            entry.data = data

        entry = types.SimpleNamespace(
            data={"host": "192.0.2.1", "coord_id": self.gateway_coord}, entry_id="a",
            options={"short_heartbeat": True}, async_on_unload=lambda fn: None,
            add_update_listener=lambda fn: None,
        )
        hass = types.SimpleNamespace(
            data={}, bus=types.SimpleNamespace(async_listen_once=lambda *args: None),
            config_entries=types.SimpleNamespace(async_update_entry=update, async_forward_entry_setups=AsyncMock()),
        )
        flow = ThinkHomeP9SOptionsFlow(entry)
        with patch.object(flow, "async_show_form", side_effect=lambda **kw: kw) as show:
            await flow.async_step_init()
            self.assertNotIn("short_heartbeat", show.call_args.kwargs["data_schema"])

        async def load():
            with patch.object(P9SClient, "start", new_callable=AsyncMock):
                await pkg.async_setup_entry(hass, entry)
            return hass.data[pkg.DOMAIN][entry.entry_id].client

        client = await load()
        self.assertFalse(client.heartbeat_diagnostics()["short_heartbeat"])
        client._set_heartbeat_mode("trial")
        self.assertFalse(updates)
        client._set_heartbeat_mode("short")
        self.assertEqual(len(updates), 1)
        entry.data = {**entry.data, "host": "192.0.2.9"}
        restored = await load()
        self.assertEqual(restored.heartbeat_diagnostics()["mode"], "short")
        entry.data = {**entry.data, "coord_id": "FFFFFFFFFFFFFFFF"}
        self.assertEqual((await load()).heartbeat_diagnostics()["mode"], "normal")
        entry.data = {**entry.data, "coord_id": self.gateway_coord}
        restored._set_heartbeat_mode("normal")
        self.assertEqual(len(updates), 2)
        self.assertEqual(entry.data, {"host": "192.0.2.9", "coord_id": self.gateway_coord})
        self.assertEqual((await load()).heartbeat_diagnostics()["mode"], "normal")

    async def test_short_heartbeat_timeout_keeps_last_session_evidence(self):
        client = P9SClient(
            "192.0.2.44", expected_coord_id=self.gateway_coord, connection_factory=self.mock.connect,
            post_login_wait=0.03, bind_interval=0.01, reconnect_delays=(5,),
            read_timeout=0.25, discovery_window=0.04, learned_short_heartbeat=True,
        )
        self.addAsyncCleanup(client.stop)
        await client.start()
        await client.wait_ready(3)
        writer = self.mock._writers[0]
        beat = build_5a(0, 4, bytes.fromhex(self.gateway_coord))
        writer.write(build_5a(0, 4, b"\xff" * 8) + beat * 3)
        await writer.drain()
        await self._wait_until(lambda: client.heartbeat_diagnostics()["recent"], timeout=3)
        session = client.heartbeat_diagnostics()["recent"][-1]
        self.assertEqual(session["result"], "read_timeout")
        self.assertEqual(session["unmatched_heartbeats"], 1)
        self.assertEqual(session["short_writes"], 3)
        self.assertEqual(session["initial_mode"], "short")
        self.assertEqual(client.heartbeat_diagnostics()["mode"], "normal")
        self.assertEqual(session["normal_writes"], 0)
        self.assertEqual(self.mock.hb_acks_received, 3)
        self.assertIsNone(session["last_clock_write_s"])
        self.assertGreaterEqual(session["duration_s"] - session["last_rx_s"], 0.24)

    async def test_heartbeat_write_failure_ends_unhealthy_session(self):
        client = await self._connected_client()
        send = client._send_raw

        async def fail_ack(raw):
            if raw[4] == 0x16:
                raise BrokenPipeError("test")
            await send(raw)

        client._send_raw = fail_ack
        self.mock._writers[0].write(build_5a(0, 4, bytes.fromhex(self.gateway_coord)))
        await self._wait_until(lambda: self.mock.connections_accepted >= 2 and client.state.ready, timeout=2)
        last = client.heartbeat_diagnostics()["recent"][-1]
        self.assertEqual(last["result"], "heartbeat_write_failed")
        self.assertEqual(last["heartbeat_rx"], 1)
        self.assertEqual(last["normal_writes"] + last["short_writes"], 0)
        self.assertIsNone(client.heartbeat_age)

    async def test_cmd06_write_failure_reverts_without_second_reply(self):
        client = P9SClient(
            "192.0.2.44", expected_coord_id=self.gateway_coord, connection_factory=self.mock.connect,
            post_login_wait=0.01, bind_interval=0.001, reconnect_delays=(0.02,), discovery_window=0.02,
        )
        client._set_heartbeat_mode("cmd06_trial")
        send = client._send_raw
        attempts = []

        async def fail_ack(raw):
            if raw[4] in (0x06, 0x16):
                attempts.append(raw[4])
                raise BrokenPipeError("test")
            await send(raw)

        client._send_raw = fail_ack
        self.addAsyncCleanup(client.stop)
        await client.start()
        await client.wait_ready(timeout=3)
        self.mock._writers[0].write(build_5a(0, 4, bytes.fromhex(self.gateway_coord)))
        await self._wait_until(lambda: self.mock.connections_accepted >= 2 and client.state.ready, timeout=3)
        diag = client.heartbeat_diagnostics()
        self.assertEqual(attempts, [6])
        self.assertEqual(diag["mode"], "normal")
        self.assertGreater(diag["cooldown_s"], 1790)
        self.assertEqual(diag["recent"][-1]["cmd06_writes"], 0)
        self.assertEqual(diag["recent"][-1]["result"], "heartbeat_write_failed")
        self.assertIsNone(client.heartbeat_age)

    async def test_floor_unlock_button_only_controls_selected_zone(self):
        from unittest.mock import patch
        from custom_components.thinkhome_p9s import DOMAIN, ThinkHomeRuntime, button
        from homeassistant.exceptions import HomeAssistantError

        client = await self._connected_client()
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

    async def test_ac_rediscovery_button_only_adds_real_zones(self):
        from unittest.mock import patch
        from custom_components.thinkhome_p9s import DOMAIN, ThinkHomeRuntime, button, client as mod
        from custom_components.thinkhome_p9s.climate import DynamicClimateManager, ThinkHomeACZone
        from custom_components.thinkhome_p9s.diagnostics import build_diagnostics_payload
        from homeassistant.exceptions import HomeAssistantError

        self.mock.initial_ac_routes = [1, 2, 3, 4, 5]
        client = await self._connected_client()
        runtime = ThinkHomeRuntime(client, self.gateway_coord)
        climates, buttons, unsubs, sent = [], [], [], []
        manager = DynamicClimateManager(runtime, climates.extend)
        client.add_listener(manager.sync_live_entities)
        manager.sync_live_entities()
        manager.restore_known_ac_routes([(self.tid_ac, 7)])
        original = {e._route: e for e in climates if e._tid == self.tid_ac}
        self.assertEqual(set(original), {1, 2, 3, 4, 5, 7})
        hass = types.SimpleNamespace(data={DOMAIN: {"entry": runtime}})
        entry = types.SimpleNamespace(entry_id="entry", options={}, async_on_unload=unsubs.append)
        await button.async_setup_entry(hass, entry, buttons.extend)
        refresh, = [b for b in buttons if isinstance(b, button.ThinkHomeRediscoverACButton)]
        original_buttons = buttons.copy()
        self.assertEqual(refresh._attr_name, "重新发现空调分区")
        send = client._send_raw

        async def record(frame, **kwargs):
            sent.append(frame)
            await send(frame, **kwargs)

        client._send_raw = record
        runtime.read_only = True
        with self.assertRaisesRegex(HomeAssistantError, "只读"):
            await refresh.async_press()
        self.assertFalse(sent)
        runtime.read_only = False
        self.mock.initial_ac_routes = [1, 7]
        with patch.object(mod, "AC_SCAN_WINDOW_SECONDS", 0.12):
            await refresh.async_press()
            self.assertFalse(refresh.available)
            with self.assertRaisesRegex(HomeAssistantError, "正在进行"):
                await refresh.async_press()
            # A positive control echo, an empty slot and a heating zone are not discoveries.
            for body in ("111500000600004018", "811500000600000100", "811600000600000101"):
                raw = build_5a(0, 0x90, bytes.fromhex(self.tid_ac + "FFFE01" + body))
                await client._handle_frame(StreamParser5A().feed(raw)[0])
            await self.mock.push_ac_zone_report(self.tid_ac, 8, 22)
            await self.mock.push_ac_zone_report(self.tid_ac, 8, 23)
            await self._wait_until(lambda: refresh.available, timeout=2)
        self.assertEqual(len(sent), 1)
        self.assertEqual(sent[0], build_cmd0a_bind(self.tid_ac, sent[0][2]))
        self.assertEqual(client.ac_scan.summary, "扫描结束，收到 3 路，新增 1 路（8）")
        self.assertEqual(client.state.ac_session_routes[self.tid_ac], {1, 2, 3, 4, 5, 7, 8})
        self.assertEqual(self.mock.connections_accepted, 1)
        self.assertEqual(buttons, original_buttons)
        self.assertIn((self.tid_ac, 6), client.state.floor_zones)
        self.assertEqual([e._route for e in climates if isinstance(e, ThinkHomeACZone)], [1, 2, 3, 4, 5, 7, 8])
        self.assertTrue(all(e in climates for e in original.values()))
        zones = build_diagnostics_payload(runtime, entry)["ac_zones"]
        self.assertEqual({z["route"]: z["passes_entity_filter"] for z in zones if z["route"] in (6, 8)},
                         {6: False, 8: True})
        self.assertNotIn(self.tid_ac, str(client.ac_scan.snapshot()))
        self.assertIsNone(client._ac_refresh_timer)
        unsubs[0]()

    async def test_ac_rediscovery_empty_interrupted_and_stale(self):
        from unittest.mock import patch
        from custom_components.thinkhome_p9s import client as mod

        client = await self._connected_client()
        previous = dict(client.state.ac_zones)
        self.mock.initial_ac_routes = []
        with patch.object(mod, "AC_SCAN_WINDOW_SECONDS", 0.05):
            await client.async_rediscover_ac()
            await asyncio.sleep(0.1)
        self.assertEqual(client.ac_scan.snapshot()["valid_route_count"], 0)
        self.assertEqual(client.state.ac_zones, previous)
        await client.async_rediscover_ac()
        await self.mock.drop_all_clients()
        await self._wait_until(lambda: self.mock.connections_accepted >= 2 and client.state.ready, timeout=3)
        self.assertEqual(client.ac_scan.status, "interrupted")
        self.assertIsNone(client._ac_refresh_timer)
        self.assertEqual(client.state.ac_zones, previous)
        self.assertFalse(client.ac_refresh_targets)
        with self.assertRaisesRegex(ValueError, "还没有收到空调状态"):
            await client.async_rediscover_ac()

    async def test_mismatched_gateway_and_stale_scan_send_nothing(self):
        from custom_components.thinkhome_p9s import client as mod
        from unittest.mock import AsyncMock
        client = await self._connected_client()
        client._send_raw = AsyncMock()
        client.state.coord_id = "FFFFFFFFFFFFFFFF"
        with self.assertRaisesRegex(ConnectionError, "身份不匹配"):
            await client.async_set_switch(self.tid_p8c_a, 6, True)
        with self.assertRaises(ConnectionError):
            await client.async_rediscover_ac()
        client.state.coord_id = self.gateway_coord
        client._last_live_signal = mod.monotonic() - 30
        with self.assertRaises(ConnectionError):
            await client.async_rediscover_ac()
        client._send_raw.assert_not_awaited()
        self.assertIsNone(client.ac_scan)
        self.assertEqual(self.mock.connections_accepted, 1)

    async def test_queued_refresh_and_clock_respect_read_only_before_write(self):
        from unittest.mock import patch

        client = await self._connected_client()
        allowed = True
        client._control_allowed = lambda: allowed
        with patch.object(client._writer, "write") as write:
            async with client._tx_lock:
                refresh = asyncio.create_task(client.async_rediscover_ac())
                clock = asyncio.create_task(client.async_sync_time())
                await asyncio.sleep(0)
                allowed = False
            for task in (refresh, clock):
                with self.assertRaisesRegex(ConnectionError, "只读"):
                    await task
            write.assert_not_called()
        self.assertEqual(client.ac_scan.status, "interrupted")
        self.assertEqual(client.state.time_sync_count, 0)
        self.assertIsNone(client._ac_refresh_timer)

    async def test_read_only_during_reconnect_blocks_waiting_control(self):
        from custom_components.thinkhome_p9s import client as mod
        client = await self._connected_client()
        allowed = True
        client._control_allowed = lambda: allowed
        client._last_live_signal = mod.monotonic() - 30
        pending = asyncio.create_task(client.async_set_switch(self.tid_p8c_a, 6, True))
        await asyncio.sleep(0)
        self.assertFalse(client.state.ready)
        allowed = False
        with self.assertRaisesRegex(ConnectionError, "只读"):
            await pending
        self.assertTrue(client.state.ready)
        self.assertFalse(self.mock.cmd10_received or client._pending_switch_acks)

    async def test_stale_controls_share_one_verified_reconnect(self):
        from custom_components.thinkhome_p9s import client as mod
        client = await self._connected_client()
        client._last_live_signal = client._last_heartbeat = mod.monotonic() - 28
        # A different gateway cannot keep this session alive.
        beat = build_5a(0, 4, bytes.fromhex("FFFFFFFFFFFFFFFF"))
        await client._handle_frame(StreamParser5A().feed(beat)[0])
        old = client._writer
        sent = []
        send = client._send_raw

        async def record(raw):
            if raw[4] == 0x10:
                sent.append((client._writer, client.state.ready, client.state.coord_id))
            await send(raw)

        client._send_raw = record
        self.assertEqual(await asyncio.gather(
            client.async_set_switch(self.tid_p8c_a, 6, True),
            client.async_set_ac_temperature(self.tid_ac, 2, 24),
            client.async_set_dimmer_brightness(self.tid_p8c_a, 4, 50, wait_ack=False),
        ), [True, True, True])
        self.assertIsNot(client._writer, old)
        self.assertEqual(sent, [(client._writer, True, self.gateway_coord)] * 3)
        self.assertEqual(client.control_reconnects, 1)
        self.assertEqual(self.mock.connections_accepted, 2)
        self.assertEqual(self.mock.cmd10_received.count((self.tid_p8c_a, 6, 255)), 1)
        self.assertFalse(client._pending_switch_acks or client._pending_cmd_acks)
        client._last_live_signal = mod.monotonic() - 60
        beat = build_5a(0, 4, bytes.fromhex(self.gateway_coord))
        await client._handle_frame(StreamParser5A().feed(beat)[0])
        self.assertTrue(await client.async_set_switch(self.tid_p8c_a, 6, False))
        self.assertEqual(self.mock.connections_accepted, 2)

    async def test_failed_recovery_never_sends_delayed_control(self):
        from unittest.mock import patch
        from custom_components.thinkhome_p9s import client as mod
        client = await self._connected_client()
        client._last_heartbeat = None
        client._last_live_signal = mod.monotonic() - 30
        with patch.object(mod, "CONTROL_READY_TIMEOUT", 0.03):
            with self.assertRaisesRegex(ConnectionError, "未发送控制指令"):
                await client.async_set_switch(self.tid_p8c_a, 6, True)
        await client.wait_ready(3)
        self.assertFalse(self.mock.cmd10_received)
        self.assertFalse(client._pending_switch_acks)

    async def test_only_current_terminal_status_keeps_control_session_live(self):
        from custom_components.thinkhome_p9s import client as mod
        client = await self._connected_client()
        client._last_live_signal = client._last_heartbeat = mod.monotonic() - 35
        for tid in ("FFFFFFFFFFFFFFFF", self.tid_p8c_a):
            raw = build_5a(0, 0x90, bytes.fromhex(tid + "FFFE018111000006000000FF"))
            await client._handle_frame(StreamParser5A().feed(raw)[0])
            self.assertEqual(client.silent_seconds < 27, tid == self.tid_p8c_a)
        self.assertGreater(client.heartbeat_age, 30)
        self.assertTrue(await client.async_set_switch(self.tid_p8c_a, 6, False))
        self.assertEqual(self.mock.connections_accepted, 1)

    async def test_lost_ack_does_not_resend_control(self):
        client = await self._connected_client()
        original = client._send_raw
        sent = []

        async def drop(raw):
            if raw[4] == 0x10:
                sent.append(raw)
                return
            await original(raw)

        client._send_raw = drop
        with self.assertRaisesRegex(TimeoutError, "未收到网关回执"):
            await client.async_set_switch(self.tid_p8c_a, 6, True, timeout=0.01)
        self.assertEqual(len(sent), 1)
        self.assertEqual(self.mock.connections_accepted, 1)
        self.assertFalse(client._pending_switch_acks)

    async def test_ac_scan_once_from_options_to_result(self) -> None:
        from unittest.mock import patch
        from custom_components.thinkhome_p9s import DOMAIN, ThinkHomeRuntime, _async_update_listener
        from custom_components.thinkhome_p9s import client as mod
        from custom_components.thinkhome_p9s.climate import DynamicClimateManager
        from custom_components.thinkhome_p9s.config_flow import ThinkHomeP9SOptionsFlow
        from custom_components.thinkhome_p9s.diagnostics import build_diagnostics_payload
        from custom_components.thinkhome_p9s.sensor import DynamicSensorManager

        self.assertEqual(mod.AC_SCAN_WINDOW_SECONDS, 90)
        self.assertEqual(mod.DEFAULT_DISCOVERY_WINDOW_SECONDS, 45)
        self.mock.initial_ac_routes = [1, 2, 3, 4, 5]
        client = P9SClient(
            "192.0.2.44", expected_coord_id=self.gateway_coord, connection_factory=self.mock.connect,
            post_login_wait=0.03, bind_interval=0.01, reconnect_delays=(0.01,),
            discovery_window=0.05,
        )
        runtime = ThinkHomeRuntime(client, self.gateway_coord)
        entry = types.SimpleNamespace(entry_id="ac", options={})
        hass = types.SimpleNamespace(
            data={DOMAIN: {"ac": runtime}},
            config_entries=types.SimpleNamespace(
                async_update_entry=lambda entry, options: setattr(entry, "options", options)
            ),
        )
        climates, sensors, sent = [], [], []
        client.add_listener(DynamicClimateManager(runtime, climates.extend).sync_live_entities)
        client.add_listener(DynamicSensorManager(runtime, sensors.extend).sync_live_entities)
        original = client._send_raw

        async def record(frame):
            sent.append(frame[4])
            await original(frame)

        client._send_raw = record
        await client.start()
        try:
            await self._wait_until(lambda: self.mock.discovery_closed_cleanly)
            self.assertIsNone(client.ac_scan)
            opts = {"read_only": True, "ac_scan_once": True, "rescan_now": True}
            result = await ThinkHomeP9SOptionsFlow(entry).async_step_init(opts)
            entry.options = result["data"]
            with patch.object(mod, "AC_SCAN_WINDOW_SECONDS", 0.4):
                await _async_update_listener(hass, entry)
                self.assertFalse(entry.options["ac_scan_once"] or entry.options["rescan_now"])
                self.assertTrue(runtime.read_only)
                await _async_update_listener(hass, entry)
                await self._wait_until(lambda: client.ac_scan is not None and client.state.ready)
                await asyncio.sleep(0.12)
                self.assertTrue(self.mock.discovery_flag)
                for coord in (self.gateway_coord, "FFFFFFFFFFFFFFFF"):
                    beat, = StreamParser5A().feed(build_5a(0, 0x04, bytes.fromhex(coord)))
                    await client._handle_frame(beat)
                await self.mock.push_ac_zone_report(self.tid_ac, 6, 24)
                await self._wait_until(lambda: client.ac_scan.status == "finished")
                await self._wait_until(lambda: not self.mock.discovery_flag)
            self.assertEqual(self.mock.connections_accepted, 2)
            scan_sensor, = [s for s in sensors if s._spec.key == "ac_scan"]
            self.assertEqual(scan_sensor.native_value, "扫描结束，收到 6 路有效状态（1、2、3、4、5、6）")
            self.assertEqual(sum(e._tid == self.tid_ac for e in climates), 6)
            snapshot = scan_sensor.extra_state_attributes
            self.assertEqual(snapshot["heartbeat_count"], 1)
            self.assertLessEqual(snapshot["last_heartbeat_s"], snapshot["elapsed_seconds"])
            self.assertEqual(snapshot["reports"][-1]["route"], 6)
            self.assertNotIn(self.tid_ac, str(snapshot))
            self.assertEqual(build_diagnostics_payload(runtime, entry)["ac_scan"], snapshot)
            await client.async_trigger_rescan()
            await self._wait_until(lambda: self.mock.connections_accepted == 3 and client.state.ready and not self.mock.discovery_flag)
            self.assertEqual(client.discovery_window, 0.05)
            self.assertEqual(scan_sensor.extra_state_attributes, snapshot)
            # The end of the scan freezes only its summary. Later spontaneous
            # reports still create entities even after discovery is closed.
            await self.mock.push_ac_zone_report(self.tid_ac, 8, 23)
            await self._wait_until(lambda: sum(e._tid == self.tid_ac for e in climates) == 7)
            self.assertEqual(scan_sensor.extra_state_attributes, snapshot)
            self.assertNotIn(0x10, sent)
            self.assertNotIn(0x08, sent)
        finally:
            await client.stop()

    async def test_ac_0157_sequence_and_non_contiguous_route(self) -> None:
        from unittest.mock import patch
        from custom_components.thinkhome_p9s import ThinkHomeRuntime
        from custom_components.thinkhome_p9s.ac_scan import ACScan
        from custom_components.thinkhome_p9s.climate import DynamicClimateManager

        client = P9SClient("192.0.2.44", expected_coord_id=self.gateway_coord)
        runtime = ThinkHomeRuntime(client, self.gateway_coord)
        added = []
        client.add_listener(DynamicClimateManager(runtime, added.extend).sync_live_entities)
        parser = StreamParser5A()

        async def report(cmd, payload):
            data = bytes.fromhex(self.tid_ac + payload)
            frame, = parser.feed(build_5a(0, cmd, data))
            await client._handle_frame(frame)

        await report(7, "0005050157010209")
        self.assertEqual(client.state.discovered_terminals[self.tid_ac].hw_type, 0x0157)
        client.ac_scan = ACScan("2026-12-20T00:00:00", 90, _start=0)
        await report(0x90, "FFFE011F6100010501000000000000000000")
        self.assertFalse(added)
        with patch("custom_components.thinkhome_p9s.ac_scan.monotonic") as now:
            for route in range(1, 6):
                now.return_value = 8.98 + 11 * (route - 1)
                await report(0x90, f"FFFE0181150000{route:02X}00000101")
            self.assertEqual(len(added), 5)
            # Hypothetical additional unit. There is no guarantee its address is 6.
            now.return_value = 63.98
            await report(0x90, "FFFE01811500000800004018")
            now.return_value = 90.7
            client.ac_scan.finish(interrupted=False)
        self.assertEqual([e._route for e in added], [1, 2, 3, 4, 5, 8])
        self.assertEqual(client.ac_scan.snapshot()["reports"][-1]["first_report_s"], 63.98)
        self.assertIn("（1、2、3、4、5、8）", client.ac_scan.summary)

    async def test_ac_scan_interrupted_and_excludes_non_poll_data(self) -> None:
        client = P9SClient(
            "192.0.2.44", expected_coord_id=self.gateway_coord, connection_factory=self.mock.connect,
            post_login_wait=0.03, bind_interval=0.01, reconnect_delays=(5,),
        )
        await client.async_trigger_rescan(ac_scan=True)
        await client.start()
        try:
            await client.wait_ready(timeout=3)
            self.assertEqual(client.ac_scan.window_seconds, 90)
            parser = StreamParser5A()
            for body in ("111500000600004018", "811600000600000101", "811500000700000100",
                         "1F91000001DA15010300", "811500000000004018"):
                frame, = parser.feed(build_5a(0, 0x90, bytes.fromhex(self.tid_ac + "FFFE01" + body)))
                await client._handle_frame(frame)
            await self.mock.drop_all_clients()
            await self._wait_until(lambda: not client.state.connected, timeout=2)
            result = client.ac_scan.snapshot()
            self.assertEqual(result["status"], "interrupted")
            self.assertEqual([z["route"] for z in result["reports"]], [2, 3, 7])
            self.assertEqual(result["valid_route_count"], 2)
            self.assertFalse(client._ac_scan_pending)
        finally:
            await client.stop()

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
            self.assertEqual(client.state.time_sync_count, 0)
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

    async def test_p4dc_discovery_and_brightness_round_trip(self) -> None:
        from unittest.mock import AsyncMock
        from custom_components.thinkhome_p9s import ThinkHomeRuntime, light, switch

        client = P9SClient("192.0.2.1")
        client.state.connected = client.state.ready = True
        client._writer = types.SimpleNamespace(is_closing=lambda: False)
        client._send_raw = AsyncMock()
        runtime = ThinkHomeRuntime(client, "001AC10499998888")
        lights, switches = [], []
        client.add_listener(light.DynamicLightManager(runtime, lights.extend).sync_live_entities)
        client.add_listener(switch.DynamicSwitchManager(runtime, switches.extend).sync_live_entities)
        parser = StreamParser5A()
        tid = "041BE90000000001"
        client._session_bound.add(tid)

        async def report(cmd, data):
            await client._handle_frame(parser.feed(build_5a(0, cmd, bytes.fromhex(tid + data)))[0])

        await report(7, "000506001801071801")
        self.assertEqual(runtime.terminals[tid].product, "P4DC")
        self.assertEqual(len(lights), 4)
        for ch, entity in enumerate(lights, 1):
            self.assertEqual(entity._attr_unique_id, f"thinkhome_p9s_{tid.lower()}_dim_{ch}")
            self.assertEqual(entity._attr_supported_color_modes, {light.ColorMode.BRIGHTNESS})
            self.assertIsNone(entity.brightness)

        await report(0x90, "FFFE01811200000400000064")
        self.assertEqual(lights[3].brightness, 255)
        await lights[3].async_turn_on(brightness=128)
        tx = parser.feed(client._send_raw.call_args.args[0])[0]
        self.assertEqual(tx.cmd, 0x10)
        self.assertEqual(tx.data[14:22].hex(), "1200000400000032")
        await report(0x90, "FFFE01111200000400000032")
        self.assertEqual(lights[3].brightness, 128)
        self.assertIs(lights[3].is_on, True)
        await report(0x90, "FFFE01811200000400000000")
        self.assertIs(lights[3].is_on, False)
        self.assertEqual(lights[3].brightness, 0)
        # Relay echoes must not generate another set of controls for a known P4DC.
        await report(0x90, "FFFE01811100000100000000")
        await report(0x90, "FFFE01811100000200000000")
        self.assertEqual(switches, [])
        self.assertEqual(len(lights), 4)

        # A second unit can send its first brightness value before its hardware report.
        tid = "041BE90000000002"
        await report(0x90, "FFFE01811200000400000064")
        await report(7, "000506001801071802")
        self.assertEqual(len({e._attr_unique_id for e in lights}), 8)
        self.assertEqual(len(lights), 8)
        self.assertEqual(lights[4].brightness, 255)
        self.assertEqual(lights[3].brightness, 0)

    async def test_p4dc_direct_sliders_and_on_restore_each_channel(self):
        from unittest.mock import AsyncMock
        from custom_components.thinkhome_p9s import DOMAIN, ThinkHomeRuntime, light, number
        from custom_components.thinkhome_p9s.const import PLATFORMS
        from homeassistant.exceptions import HomeAssistantError

        self.assertIn("number", PLATFORMS)
        client = P9SClient("192.0.2.1")
        client.state.connected = client.state.ready = True
        client._writer = types.SimpleNamespace(is_closing=lambda: False)
        client._send_raw = AsyncMock()
        runtime = ThinkHomeRuntime(client, "001AC10499998888")
        hass = types.SimpleNamespace(data={DOMAIN: {"test": runtime}})
        cleanup, sliders, lights = [], [], []
        entry = types.SimpleNamespace(entry_id="test", async_on_unload=cleanup.append)
        await number.async_setup_entry(hass, entry, sliders.extend)
        await light.async_setup_entry(hass, entry, lights.extend)
        parser = StreamParser5A()
        t1, t2 = "041BE90000000001", "041BE90000000002"
        client._session_bound.update((t1, t2))

        async def report(tid, cmd, data):
            await client._handle_frame(parser.feed(build_5a(0, cmd, bytes.fromhex(tid + data)))[0])

        def check_tx(tid, ch, pct):
            client._send_raw.assert_awaited_once()
            tx, = parser.feed(client._send_raw.call_args.args[0])
            self.assertEqual(tx.cmd, 0x10)
            self.assertEqual(tx.data[1:9], bytes.fromhex(tid))
            self.assertEqual(tx.data[14:], bytes([0x12, 0, 0, ch, 0, 0, 0, pct]))
            client._send_raw.reset_mock()

        await report(t1, 0x90, "FFFE01811200000400000025")
        self.assertFalse(sliders)
        for tid in (t1, t1, t2):
            await report(tid, 7, "000506001801071801")
        self.assertEqual(len(sliders), 8)
        self.assertEqual(len({s._attr_unique_id for s in sliders}), 8)
        ch4 = next(e for e in lights if e._tid == t1 and e._channel == 4)
        self.assertEqual(sliders[3].native_value, 37)
        self.assertIsNone(sliders[7].native_value)
        for s in sliders:
            self.assertEqual(s._attr_mode, number.NumberMode.SLIDER)
            self.assertEqual((s._attr_native_min_value, s._attr_native_max_value, s._attr_native_step), (0, 100, 1))
            self.assertEqual(s._attr_native_unit_of_measurement, "%")
        for ch in range(1, 5):
            for pct in (0, 1, 50, 100):
                await sliders[ch-1].async_set_native_value(pct)
                check_tx(t1, ch, pct)
        # Writes alone must not overwrite confirmed state or the restore value.
        self.assertEqual(sliders[3].native_value, 37)
        await ch4.async_turn_off()
        check_tx(t1, 4, 0)
        await report(t1, 0x90, "FFFE01111200000400000000")
        self.assertEqual(sliders[3].native_value, 0)
        await ch4.async_turn_on()
        check_tx(t1, 4, 37)
        await report(t1, 0x90, "FFFE01811200000400000025")
        self.assertTrue(ch4.is_on)
        self.assertEqual(ch4.brightness, 94)
        self.assertEqual(sliders[3].native_value, 37)
        await ch4.async_turn_on(brightness=128)
        check_tx(t1, 4, 50)
        await report(t1, 0x90, "FFFE01111200000400000032")
        self.assertEqual(sliders[3].native_value, 50)
        await ch4.async_turn_on(brightness=0)
        check_tx(t1, 4, 0)
        with self.assertRaisesRegex(HomeAssistantError, "色温"):
            await ch4.async_turn_on(brightness=128, color_temp_kelvin=3500)
        client._send_raw.assert_not_awaited()
        for entity in lights:
            if entity is not ch4:
                await entity.async_turn_on()
                check_tx(entity._tid, entity._channel, 100)
        for invalid in (-1, 101):
            with self.assertRaises(HomeAssistantError):
                await sliders[3].async_set_native_value(invalid)
        runtime.read_only = True
        with self.assertRaises(HomeAssistantError):
            await sliders[3].async_set_native_value(60)
        client._send_raw.assert_not_awaited()
        for unsubscribe in cleanup:
            unsubscribe()

    async def test_other_dimmer_uses_host_default_without_p4dc_sliders(self):
        from unittest.mock import AsyncMock
        from custom_components.thinkhome_p9s import DOMAIN, ThinkHomeRuntime, light, number
        from custom_components.thinkhome_p9s.const import HW_TYPE_DIMMER_4CH

        tid = "041BE90000000003"
        client = P9SClient("192.0.2.1")
        runtime = ThinkHomeRuntime(client, "001AC10499998888")
        client.state._ensure_discovered(tid).hw_type = HW_TYPE_DIMMER_4CH
        client.async_set_dimmer_brightness = AsyncMock()
        sliders = []
        await number.async_setup_entry(
            types.SimpleNamespace(data={DOMAIN: {"test": runtime}}),
            types.SimpleNamespace(entry_id="test", async_on_unload=lambda fn: None), sliders.extend)
        self.assertFalse(sliders)
        await light.ThinkHomeDimmerLight(runtime, tid, 1).async_turn_on()
        client.async_set_dimmer_brightness.assert_awaited_once_with(tid, 1, 20, wait_ack=False)

    async def test_legacy_auto_clock_option_cannot_reenable_clock_writes(self) -> None:
        from unittest.mock import AsyncMock
        from custom_components.thinkhome_p9s import DOMAIN, ThinkHomeRuntime, _async_update_listener

        coord = "001AC10499998888"
        client = P9SClient("192.0.2.1", expected_coord_id=coord)
        client.state.connected = client.state.ready = True
        client.state.coord_id = coord
        client._writer = types.SimpleNamespace(is_closing=lambda: False)
        client._send_raw = AsyncMock()
        entry = types.SimpleNamespace(entry_id="entry", options={})
        hass = types.SimpleNamespace(data={DOMAIN: {"entry": ThinkHomeRuntime(client, coord)}})
        parser = StreamParser5A()
        request = parser.feed(build_5a(1, 7, bytes.fromhex(coord + "0003080000000000000000")))[0]
        beat = parser.feed(build_5a(1, 4, bytes.fromhex(coord)))[0]
        for options in ({"auto_time_sync": True}, {"auto_time_sync": False}, {}):
            with self.subTest(options=options):
                entry.options = options
                await _async_update_listener(hass, entry)
                client._send_raw.reset_mock()
                await client._handle_frame(request)
                await client._handle_frame(beat)
                self.assertEqual([c.args[0][4] for c in client._send_raw.call_args_list], [0x16])
                self.assertEqual(client.state.time_sync_count, 0)

    async def test_connection_warning_identifies_host_and_empty_timeout(self) -> None:
        client = P9SClient("192.0.2.1", reconnect_delays=(0.01,))

        async def fail():
            client._stop_event.set()
            raise TimeoutError()

        client._run_single_session = fail
        with self.assertLogs("custom_components.thinkhome_p9s.client", level="WARNING") as logs:
            await client._run_loop()
        self.assertIn("192.0.2.1:3030", logs.output[0])
        self.assertIn("TimeoutError", logs.output[0])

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
        client._writer = types.SimpleNamespace(is_closing=lambda: False)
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
        for action, op, val in (
            (players[0].async_media_play, 0x50, 1),
            (players[0].async_media_pause, 0x50, 2),
            (players[0].async_media_stop, 0x50, 0),
            (players[0].async_media_previous_track, 0x51, 0),
            (players[0].async_media_next_track, 0x51, 1),
        ):
            await action()
            frame, = parser.feed(sent_frames[-1])
            self.assertEqual(frame.data[13:], bytes([0x10, 0x18, 0, 0, 1, 0, 0, op, val]))
        await players[0].async_set_volume_level(0.45)
        for raw in sent_frames:
            self.assertEqual(int.from_bytes(raw[2:4], "big"), len(raw) - 7)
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

    async def test_clock_service_invalid_target_never_falls_back(self) -> None:
        from unittest.mock import AsyncMock
        from homeassistant.exceptions import HomeAssistantError

        pkg = importlib.import_module("custom_components.thinkhome_p9s")
        services = {}
        coord = "001AC10499998888"
        client = P9SClient("192.0.2.1")
        client.async_sync_time = AsyncMock()
        hass = types.SimpleNamespace(
            data={pkg.DOMAIN: {"entry": pkg.ThinkHomeRuntime(client, coord)}},
            services=types.SimpleNamespace(
                async_register=lambda domain, name, handler: services.update({name: handler})
            ),
        )
        pkg._ensure_services_registered(hass)
        for data in ({"coord_id": "DEADBEEF"}, {"coord_id": ":-"}, {"datetime": "not-a-date"}):
            with self.assertRaises(HomeAssistantError):
                await services["sync_time"](types.SimpleNamespace(data=data))
        other = P9SClient("192.0.2.2")
        other.async_sync_time = AsyncMock()
        hass.data[pkg.DOMAIN]["other"] = pkg.ThinkHomeRuntime(other, "001AC10499998889", read_only=True)
        with self.assertRaisesRegex(HomeAssistantError, "只读"):
            await services["sync_time"](types.SimpleNamespace(data={}))
        other.async_sync_time.assert_not_awaited()
        client.async_sync_time.assert_not_awaited()
        await services["sync_time"](types.SimpleNamespace(data={"coord_id": coord.lower()}))
        client.async_sync_time.assert_awaited_once_with(None, source="service")

    async def test_clock_local_midnight_and_independent_gateway_sample(self) -> None:
        from datetime import datetime, timedelta, timezone
        from unittest.mock import AsyncMock

        coord = "001AC10499998888"
        local = datetime(2026, 12, 19, 0, 5, 42, tzinfo=timezone(timedelta(hours=8)))
        client = P9SClient("192.0.2.1", local_now=lambda: local)
        st = client.state
        st.connected = st.ready = True
        st.coord_id = coord
        client._writer = types.SimpleNamespace(is_closing=lambda: False)
        client._send_raw = AsyncMock()
        parser = StreamParser5A()

        async def report(payload: str) -> None:
            frame = build_5a(1, 7, bytes.fromhex(coord + "000308" + payload))
            await client._handle_frame(parser.feed(frame)[0])

        client._in_discovery_window = True
        await report("0000000000000000")
        self.assertIsNone(st.gateway_offset_seconds)
        with self.assertRaises(ConnectionError):
            await client.async_sync_time()
        client._send_raw.assert_not_awaited()
        client._in_discovery_window = False

        await report("EA070C1306080B2A")  # 08:11:42 vs HA 00:05:42
        self.assertEqual(st.gateway_offset_seconds, 8 * 3600 + 360)
        self.assertIsNone(st.clock_source)
        client._send_raw.assert_not_awaited()
        await client.async_sync_time()
        self.assertEqual(st.clock_source, "manual")
        self.assertFalse(st.gateway_report_after_send)
        self.assertEqual(st.clock_diagnostics()["panel_clock_status"], "no_readback")
        self.assertEqual(client._send_raw.call_args.args[0][16:24], bytes.fromhex("EA070C130600052A"))
        await report("EA070C1306000529")
        self.assertEqual(st.gateway_offset_seconds, -1)
        self.assertTrue(st.gateway_report_after_send)
        self.assertEqual(st.time_sync_count, 1)  # gateway samples never trigger writes
        await client.async_sync_time(datetime.fromisoformat("2026-12-18T16:06:01+00:00"))
        self.assertEqual(client._send_raw.call_args.args[0][16:24], bytes.fromhex("EA070C1306000601"))
        self.assertEqual(st.clock_sent_at, "2026-12-19T00:05:42+08:00")
        self.assertFalse(st.gateway_report_after_send)
        client._send_raw.side_effect = ConnectionError("disconnected")
        with self.assertRaises(ConnectionError):
            await client.async_sync_time()
        self.assertEqual(st.time_sync_count, 2)
        self.assertEqual(st.last_time_sync_iso, "2026-12-19T00:06:01+08:00")

    async def test_heartbeat_only_acks_after_midnight_and_wall_time_step(self) -> None:
        from datetime import datetime, timedelta
        from unittest.mock import AsyncMock

        coord = "001AC10499998888"
        wall = datetime.fromisoformat("2026-12-18T23:59:50+08:00")
        client = P9SClient("192.0.2.1", local_now=lambda: wall)
        client.state.connected = client.state.ready = True
        client.state.coord_id = coord
        client._writer = types.SimpleNamespace(is_closing=lambda: False)
        client._send_raw = AsyncMock()
        parser = StreamParser5A()
        beat = parser.feed(build_5a(1, 4, bytes.fromhex(coord)))[0]
        await client.async_sync_time()
        for jump in (timedelta(seconds=20), timedelta(hours=1), timedelta(days=1)):
            wall += jump
            await client._handle_frame(beat)
        self.assertEqual(client.state.clock_source, "manual")
        self.assertEqual(client.state.time_sync_count, 1)
        self.assertEqual([c.args[0][4] for c in client._send_raw.call_args_list], [8, 0x16, 0x16, 0x16])

    async def test_display_enable_does_not_write_clock(self) -> None:
        from unittest.mock import AsyncMock

        coord = "001AC10499998888"
        k8 = "101BE203CCCC0001"
        client = P9SClient("192.0.2.1")
        client.state.connected = client.state.ready = True
        client.state.coord_id = coord
        client._writer = types.SimpleNamespace(is_closing=lambda: False)
        client._send_raw = AsyncMock()
        client._send_cmd10_with_ack = AsyncMock(return_value=True)
        await client.async_set_panel_show_item(k8, 4, True, wait_ack=False)
        await client.async_set_panel_show_item(k8, 3, True)
        await client.async_set_panel_show_item(k8, 4, False)
        client._send_raw.assert_not_awaited()
        await client.async_set_panel_show_item(k8, 4, True)
        self.assertIsNone(client.state.clock_source)
        client._send_raw.assert_not_awaited()
        parser = StreamParser5A()
        for prefix in ("001AC104FFFFFFFF000308", coord + "010308", coord + "000309"):
            frame = build_5a(1, 7, bytes.fromhex(prefix + "EA070C130600000A"))
            await client._handle_frame(parser.feed(frame)[0])
        self.assertIsNone(client.state.gateway_report_at)
        self.assertIsNone(client.state.gateway_time)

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

    async def test_ha_k8pro_entities_manual_sync_and_slot0_bind(self) -> None:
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

        # Read CMD 0x07 sub 3 without sending an automatic time update.
        parser = StreamParser5A()
        req = build_5a(1, 0x07, bytes.fromhex(coord + "000308E407010103000000"))
        await client._handle_frame(parser.feed(req)[0])
        self.assertEqual(client.state.time_sync_count, 0)
        self.assertIsNotNone(client.state.gateway_report_at)
        self.assertFalse(sent_frames)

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
        self.assertEqual(client.state.time_sync_count, 1)
        self.assertEqual(client.state.clock_source, "button")
        self.assertEqual(len(sent_frames), 1)
        self.assertEqual(sent_frames[0][4], 0x08)
        self.assertEqual(sent_frames[0][13:16], bytes.fromhex("000308"))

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

        # A missing display echo must not manufacture a successful state.
        self.assertFalse(switches[2]._attr_entity_registry_enabled_default)
        self.assertEqual(switches[2]._attr_name, "屏幕显示用电量")
        with self.assertRaises(TimeoutError):
            await client.async_set_panel_show_item(k8, 4, False, timeout=0.01)
        self.assertIsNone(switches[0].is_on)

        async def _echo_display(raw: bytes) -> None:
            sent_frames.append(raw)
            ack = build_5a(1, 0x90, bytes.fromhex(k8 + "FFFE011F62000001A1020400000000000000000000"))
            await client._handle_frame(parser.feed(ack)[0])

        client._send_raw = _echo_display  # type: ignore[method-assign]
        sent_frames.clear()
        await switches[0].async_turn_off()
        client._send_raw = _capture_raw  # type: ignore[method-assign]
        self.assertEqual(sent_frames[0][23], 0xA1)
        self.assertEqual(sent_frames[0][24], 0x02)  # OFF
        self.assertEqual(sent_frames[0][25], 0x04)  # TIME
        self.assertIs(switches[0].is_on, False)

        # Read-only mode blocks display rules and manual clock writes.
        runtime.read_only = True
        with self.assertRaises(ha_exc):
            await selects[0].async_select_option("始终显示")
        with self.assertRaises(ha_exc):
            await lights[0].async_turn_off()
        with self.assertRaises(ha_exc):
            await switches[0].async_turn_on()
        with self.assertRaisesRegex(ha_exc, "只读"):
            await btn.async_press()
        self.assertEqual(client.state.time_sync_count, 1)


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

    def test_passive_ac_controller_report_and_late_zone(self) -> None:
        from custom_components.thinkhome_p9s import ThinkHomeRuntime
        from custom_components.thinkhome_p9s.climate import DynamicClimateManager
        from custom_components.thinkhome_p9s.diagnostics import build_diagnostics_payload

        client = P9SClient("192.0.2.55", 3030)
        runtime = ThinkHomeRuntime(client=client, coord_id="001AC10499998888", read_only=True)
        entry = types.SimpleNamespace(entry_id="ac", options={})
        tid = "162BE40DEEEE0001"
        parser = StreamParser5A()
        added = []
        manager = DynamicClimateManager(runtime, added.extend)

        def report(body: str) -> list:
            data = bytes.fromhex(tid + "FFFE01" + body)
            frame = parser.feed(build_5a(0, 0x90, data))[0]
            events = client.state.apply_frame(frame)
            manager.sync_live_entities()
            return events

        for other in ("1F91000001DA16010300", "1F91000001DA1501", "1F91000002DA15010300"):
            self.assertEqual(report(other), [])
        self.assertFalse(client.state.ac_da_reports)
        self.assertEqual(report("1F91000001DA15010300"), [])
        self.assertFalse(added)
        self.assertFalse(client.state.ac_zones)
        # The generic sample cache can be overwritten by a different 91 operation.
        report("1F91000001DB00000001")
        for route in range(1, 6):
            report(f"81150000{route:02X}00000101")
        report("811500000600000100")
        self.assertEqual(len(added), 5)
        client.state.ac_session_routes.clear()
        report("111500000700004018")  # control echo for a different zone
        report("811500000800000100")  # empty slot
        self.assertFalse(client.state.ac_session_routes)
        report("811500000600004018")
        self.assertEqual([e._route for e in added], [1, 2, 3, 4, 5, 6])
        diag = build_diagnostics_payload(runtime, entry)
        self.assertNotIn(tid, str(diag))
        terminal = diag["terminals"][0]
        self.assertEqual(terminal["ac_routes"], [1, 2, 3, 4, 5, 6, 7, 8])
        self.assertEqual(terminal["ac_routes_last_session"], [6])
        self.assertEqual(terminal["ac_last_da_report"]["payload_hex"], "010300")
        self.assertTrue(terminal["ac_last_da_report"]["last_ts"])
        self.assertEqual(terminal["px_profile"]["brand"], "大金")
        self.assertEqual(terminal["px_profile"]["protocol"], "Xpro")
        self.assertEqual(terminal["px_operating_mode"]["operate_type"], 1)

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


class TestEbrainHost(unittest.IsolatedAsyncioTestCase):
    tid = "162BE400ABCD0011"
    coord = "001AC10499998888"

    def setUp(self):
        from unittest.mock import AsyncMock
        self.client = P9SClient("192.0.2.11")
        self.state = self.client.state
        self.state.coord_id = self.coord
        self.state.connected = self.state.ready = True
        self.client._writer = types.SimpleNamespace(is_closing=lambda: False)
        self.client._session_bound.add(self.tid)
        self.client._send_raw = AsyncMock()

    def report(self, body):
        frame, = StreamParser5A().feed(build_5a(0, 0x90, bytes.fromhex(self.tid + "FFFE01" + body)))
        return self.state.apply_frame(frame)

    async def test_exact_heartbeat_no_extra_data_or_second_reply(self):
        self.client._set_heartbeat_mode("cmd06_trial")
        for tid in ("001AC10400000000", self.coord):
            frame, = StreamParser5A().feed(build_5a(0, 4, bytes.fromhex(tid)))
            await self.client._handle_frame(frame)
        self.client._send_raw.assert_awaited_once_with(bytes.fromhex("5AA5000106F95BB5"))
        self.assertEqual(self.state.heartbeat_count, 1)

    def test_px_catalog_roundtrip_and_unknown_keys(self):
        from custom_components.thinkhome_p9s.px_catalog import PX_CATALOG
        self.assertEqual(len(PX_CATALOG), 399)
        for keys, (class_no, brand, protocol, models) in PX_CATALOG.items():
            self.assertEqual(self.report("1F91000001DA" + bytes(keys).hex() + "00"), [])
            sample = self.state.px_profiles[self.tid]
            self.assertEqual((sample["product_class"], sample["brand"], sample["protocol"]),
                             (class_no, brand, protocol))
        self.report("1F91000001DA15050100")
        profile = self.state.px_profiles[self.tid]
        self.assertEqual((profile["brand"], profile["protocol"], profile["product_class"]),
                         ("东芝", "Xpro", "9015"))
        self.assertEqual(profile["catalog_models"], ["THK-162K"])
        self.report("1F91000001DB00000002")
        self.assertEqual(self.state.px_operating_modes[self.tid]["operate_type"], 2)
        self.assertEqual(self.state.px_profiles[self.tid], profile)
        self.report("1F91000001DA15FFFF07")
        self.assertNotIn("brand", self.state.ac_da_reports[self.tid])
        self.assertEqual(self.state.ac_da_reports[self.tid]["model_key"], 7)
        self.assertFalse(self.state.ac_zones)
        self.assertFalse(self.state.known_ac_routes)
        self.client._send_raw.assert_not_awaited()

    def test_ac_panel_state_and_two_byte_error_are_not_discovery(self):
        self.report("811500000600009001")
        self.report("811500000600ABE00C")
        zone = self.state.ac_zones[(self.tid, 6)]
        self.assertEqual(zone.panel_lock, 1)
        self.assertEqual(zone.error_code, "AB0C")
        self.assertFalse(self.state.known_ac_routes)
        self.report("811500000600004018")
        self.assertEqual(self.state.known_ac_routes, {(self.tid, 6)})
        self.assertEqual(zone.target_temp_c, 24)

    async def test_dimmer_off_echo_and_non_brightness_reports(self):
        self.report("811200000400000032")
        dm = self.state.dimmers[(self.tid, 4)]
        for attr in ("00000101", "00001003", "00002001", "00009900"):
            self.report("8112000004" + attr)
            self.assertEqual(dm.brightness, 50)
        self.assertEqual((dm.online, dm.mode, dm.overload), (True, 3, True))
        for off in ("00", "FF"):
            task = asyncio.create_task(self.client.async_set_dimmer_brightness(self.tid, 4, 0))
            await asyncio.sleep(0)
            tx = self.client._send_raw.call_args.args[0]
            self.assertEqual(tx[-7:-3], bytes.fromhex("000000FF"))
            data = bytes.fromhex(self.tid + "FFFE011112000004000000" + off)
            frame, = StreamParser5A().feed(build_5a(0, 0x90, data))
            await self.client._handle_frame(frame)
            self.assertTrue(await task)
            self.assertEqual((dm.on, dm.brightness, dm.last_nonzero_pct), (False, 0, 50))

    def test_music_transport_and_tone_are_independent(self):
        from custom_components.thinkhome_p9s import ThinkHomeRuntime
        from custom_components.thinkhome_p9s.media_player import ThinkHomeMusicZone, MediaPlayerState
        ent = ThinkHomeMusicZone(ThinkHomeRuntime(self.client, self.coord), self.tid, 1)
        for op in ("1001", "5001", "3100", "5100", "3602", "5305", "3206", "3407"):
            self.report("81180000010000" + op)
        self.assertEqual(ent.state, MediaPlayerState.PLAYING)
        attrs = ent.extra_state_attributes
        self.assertEqual([attrs[k] for k in ("effect", "play_mode", "treble", "bass")], [2, 5, 6, 7])
        for op, status in (("5002", MediaPlayerState.PAUSED), ("5000", MediaPlayerState.IDLE),
                           ("1000", MediaPlayerState.OFF)):
            self.report("81180000010000" + op)
            self.assertEqual(ent.state, status)

    def test_music_title_charset_and_truncated_reports(self):
        for marker, codec, song in ((1, "utf-8", "小夜曲"), (2, "gb2312", "月光")):
            raw = song.encode(codec)
            self.report("811800000100" + bytes([marker, 0x56, len(raw)]).hex() + raw.hex())
            self.assertEqual(self.state.music_zones[(self.tid, 1)].track_title, song)
        self.report("8118000001000156054142")
        self.report("8118000001000135024142")
        self.assertEqual(self.state.music_zones[(self.tid, 1)].track_title, "月光")
        self.assertFalse(self.report("811800000000005001"))
        self.assertNotIn((self.tid, 0), self.state.music_zones)

    async def test_fan_profile_applies_to_live_entity_and_is_reversible(self):
        from unittest.mock import AsyncMock
        from homeassistant.exceptions import HomeAssistantError
        from custom_components.thinkhome_p9s import ThinkHomeRuntime
        from custom_components.thinkhome_p9s.climate import ThinkHomeACZone
        from custom_components.thinkhome_p9s.const import PX_FAN_MAPS

        ent = ThinkHomeACZone(ThinkHomeRuntime(self.client, self.coord), self.tid, 2)
        self.report("811500000200003001")
        self.assertEqual(ent.fan_mode, "low")
        changes = []
        self.client.add_listener(lambda: changes.append(ent.fan_mode))
        raw = build_5a(0, 0x90, bytes.fromhex(self.tid + "FFFE011F91000001DA15050100"))
        for _ in range(2):
            await self.client._handle_frame(StreamParser5A().feed(raw)[0])
        self.assertEqual(changes, ["high"])
        self.assertEqual(ent.fan_modes, ["auto", "high", "medium", "low", "very_low"])
        self.client.async_set_ac_fan = AsyncMock()
        await ent.async_set_fan_mode("very_low")
        self.client.async_set_ac_fan.assert_awaited_once_with(self.tid, 2, 5)
        with self.assertRaises(HomeAssistantError):
            await ent.async_set_fan_mode("medium_high")
        for mapping in PX_FAN_MAPS.values():
            self.assertEqual(len(mapping), len(set(mapping.values())))
        self.report("1F91000001DA15FFFF00")
        self.assertEqual(ent.fan_mode, "low")
        self.client._send_raw.assert_not_awaited()

    async def test_projector_and_amplifier_source_and_action_limits(self):
        from homeassistant.exceptions import HomeAssistantError
        from custom_components.thinkhome_p9s import ThinkHomeRuntime
        from custom_components.thinkhome_p9s.media_player import ThinkHomeMusicZone
        from custom_components.thinkhome_p9s.px_catalog import PX_CATALOG

        ent = ThinkHomeMusicZone(ThinkHomeRuntime(self.client, self.coord), self.tid, 1)

        def configure(class_no):
            keys = next(k for k, v in PX_CATALOG.items() if v[0] == class_no)
            self.report("1F91000001DA" + bytes(keys).hex() + "00")

        configure("9179")
        self.assertEqual(ent.source_list, ["HDMI1", "HDMI2", "HDMI3", "HDMI4"])
        with self.assertRaises(HomeAssistantError):
            await ent.async_set_volume_level(0.75)
        with self.assertRaises(HomeAssistantError):
            await ent.async_select_source("HDMI5")
        self.client._send_raw.assert_not_awaited()
        configure("9169")
        await ent.async_select_source("HDMI6")
        raw = self.client._send_raw.call_args.args[0]
        self.assertEqual(raw[-5:-3], bytes([0x20, 31]))
        self.report("81180000010000201F")
        self.assertEqual(ent.source, "HDMI6")
        configure("9159")
        self.assertFalse(ent.source_list)
        with self.assertRaises(HomeAssistantError):
            await ent.async_select_source("HDMI1")
        configure("9189")
        with self.assertRaises(HomeAssistantError):
            await ent.async_turn_off()
        self.client._send_raw.assert_awaited_once()

    def test_long_title_across_every_tcp_boundary(self):
        data = bytes.fromhex(self.tid + "FFFE0181180000010001562C") + b"A" * 44
        raw = build_5a(0, 0x90, data)
        for cut in range(len(raw) + 1):
            parser = StreamParser5A()
            frame, = parser.feed(raw[:cut]) + parser.feed(raw[cut:])
            self.state.apply_frame(frame)
            self.assertEqual(self.state.music_zones[(self.tid, 1)].track_title, "A" * 44)

    async def test_manual_clock_host_sunday_and_legacy_sample(self):
        from datetime import datetime
        local = datetime(2026, 12, 20, 0, 5, 42)
        self.client._local_now = lambda: local

        async def sample(raw):
            msg = build_5a(0, 7, bytes.fromhex(self.coord + "000308" + raw))
            frame, = StreamParser5A().feed(msg)
            await self.client._handle_frame(frame)

        await sample("0000000000000000")
        self.client._send_raw.assert_not_awaited()
        await self.client.async_sync_time()
        frame = self.client._send_raw.call_args.args[0]
        self.assertEqual(frame[2:5], bytes.fromhex("001408"))
        self.assertEqual(frame[16:24], bytes.fromhex("07EA0C140000052A"))
        await sample("07EA0C1400000529")
        self.assertEqual(self.state.gateway_offset_seconds, -1)
        self.assertEqual(self.state.clock_diagnostics()["gateway_year_order"], "big")
        await sample("EA070C140700052A")
        await sample("07EAFF0000000000")
        self.assertEqual(self.state.gateway_year_order, "little")
        self.assertIsNone(self.state.gateway_offset_seconds)
        self.client._send_raw.assert_awaited_once()
        await self.client.async_sync_time()
        self.assertEqual(self.client._send_raw.call_args.args[0][16:24], bytes.fromhex("EA070C140700052A"))
        self.assertEqual(self.state.clock_diagnostics()["clock_sent_year_order"], "little")


if __name__ == "__main__":
    unittest.main()
