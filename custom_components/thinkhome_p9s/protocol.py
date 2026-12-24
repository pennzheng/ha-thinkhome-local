"""Pure-Python 5A-A5 universal wire protocol codec & live state store for ThinkHome P9S (v0.7.0).

Zero Home Assistant dependencies — can be imported and tested standalone.
Implements the firmware-verified (0x080137E0 / 0x0800F344 / 0x08007378 / 0x08009CB8 /
0x0800ADF4 / 0x0801A22C / 0x08025F50 / 0x080258D4 / 0x08026D48 / 0x08026B38 / 0x0801B054)
and live-verified ThinkHome P9S TCP 3030 & UDP 1011 protocols across all device families.
"""
from __future__ import annotations

from dataclasses import dataclass, field
from datetime import datetime
from decimal import Decimal, InvalidOperation
import socket
from typing import Any

from .px_catalog import PX_CATALOG
from .const import (
    BREAKER_HW_TYPES,
    CURTAIN_VAL_CLOSE,
    CURTAIN_VAL_OPEN,
    CURTAIN_VAL_STOP,
    DiscoveredTerminal,
    FAM_AC,
    FAM_CURTAIN,
    FAM_DIMMER,
    FAM_ENV_SENSOR,
    FAM_F1F2 as FAM_F1F2,  # Keep the existing protocol import alias.
    FAM_FLOOR_HEAT,
    FAM_FRESH_AIR,
    FAM_KEYPAD_10,
    FAM_KEYPAD_15,
    FAM_LEGACY_LOCK,
    FAM_MACHINERY_AIR,
    FAM_METER,
    FAM_MUSIC,
    FAM_PANEL_BIND,
    FAM_PANEL_SYNC,
    FAM_RGBW,
    FAM_SCENE_PROG,
    FAM_SECURITY,
    FAM_SWITCH,
    FAM_SYSTEM_BASE,
    FAM_THERMOSTAT,
    HW_TYPE_BREAKER_A,
    HW_TYPE_BREAKER_C,
    HW_TYPE_DIMMER_4CH,
    HW_TYPE_DIMMER_8CH,
    HW_TYPE_P8C,
    HW_TYPE_P9C,
    HW_TYPE_P9C_3P,
    HW_TYPE_P9S,
    HW_TYPE_RELAY_8CH_A,
    HW_TYPE_RGBW_2CH,
    HW_TYPE_SWITCH_3CH,
    PANEL_BIND_OP_BIND,
    PANEL_BIND_OP_CANCEL_LEARN,
    PANEL_BIND_OP_PRESS5,
    PANEL_BIND_OP_UNBIND,
    PANEL_BIND_SUB_KEY,
    PANEL_BIND_SUB_LED,
    PANEL_CLIMATE_TYPE_MAP,
    PANEL_GESTURE_MAP,
    PANEL_GESTURE_RELEASE,
    PANEL_GESTURE_SINGLE,
    PANEL_ITEM_POWER,
    PANEL_ITEM_TEMP,
    PANEL_ITEM_TIME,
    PANEL_NIGHT_MODE_MAP,
    PANEL_OP_BG_COLOR,
    PANEL_OP_CLIMATE_BIND,
    PANEL_OP_IND_COLOR,
    PANEL_OP_NIGHT_MODE,
    PANEL_OP_SHOW_ITEM,
    PANEL_TARGET_HA_EVENT,
    PANEL_TARGET_SWITCH,
    PANEL_TARGET_TYPE_MAP,
)

H5 = b"\x5a\xa5"
T5 = b"\x5b\xb5"

# Family 0x12 (Dimmer / CCT / DALI) CMD 0x10 ops.
# ThinkHome.Application.dll: 0xAB/0xAC are light-group values; 0xAD is driver metadata.
DIM_OP_BRIGHTNESS = 0x00
DIM_OP_CCT = 0xA4
DIM_OP_MODE = 0xA8
DIM_OP_GROUP_BRIGHTNESS = 0xAB
DIM_OP_GROUP_CCT = 0xAC
DIM_GROUP_MIN_KELVIN = 2700
DIM_GROUP_MAX_KELVIN = 6500
DIM_OP_DRIVER_TYPE = 0xAD
# Backward-compatible names; they are no longer interpreted as per-channel aux values.
DIM_OP_AUX_BRI = DIM_OP_GROUP_BRIGHTNESS
DIM_OP_AUX_CCT = DIM_OP_GROUP_CCT

# Family 0x15 (P9X-KT central AC) CMD 0x10 wire ops.
AC_OP_POWER = 0x10
AC_OP_MODE = 0x20
AC_OP_FAN = 0x30
AC_OP_TARGET_TEMP = 0x40
AC_OP_REMOTE_TEMP = 0x41
AC_OP_WIND_DIR = 0x50
AC_OP_ROOM_TEMP = 0x60
AC_OP_ROOM_TEMP_AVG = 0x61
AC_OP_PANEL_LOCK = 0x90
AC_OP_FAULT_STATUS = 0xA0
AC_OP_ERROR = 0xE0

# Family 0x16 (P9X-DN floor heating) CMD 0x10 wire ops.
FLOOR_OP_POWER = 0x04  # wire inverted: 0=ON, 1=OFF
FLOOR_OP_MODE = 0x05
FLOOR_OP_TARGET_TEMP = 0x06
FLOOR_OP_HEATING = 0x07
FLOOR_OP_ROOM_TEMP = 0x08
FLOOR_OP_ONLINE = 0x09
FLOOR_OP_PANEL_LOCK = 0x10
FLOOR_OP_ROOM_TEMP_AVG = 0x11
FLOOR_OP_FAULT_STATUS = 0x12
FLOOR_OP_FAULT_CODE = 0x13
# Legacy aliases: FLOOR_OP_VALVE used to point at 0x09, which is online in Application.dll.
FLOOR_OP_AUX = FLOOR_OP_HEATING
FLOOR_OP_VALVE = FLOOR_OP_HEATING

# Family 0x17 (P9X-XF central fresh air / ERV) CMD 0x10 wire ops.
FA_OP_ONLINE = 0x01
FA_OP_POWER = 0x10
FA_OP_MODE = 0x20
FA_OP_SUPPLY_FAN = 0x30
FA_OP_EXHAUST_FAN = 0x31
FA_OP_BYPASS = 0x32
FA_OP_HUMIDITY = 0x40
FA_OP_INDOOR_HUMIDITY = FA_OP_HUMIDITY
FA_OP_HUMIDITY_AVG = 0x41
FA_OP_OUTDOOR_HUMIDITY = 0x44
FA_OP_OUTDOOR_HUMIDITY_AVG = 0x45
FA_OP_TARGET_HUM = 0x46
FA_OP_PM25 = 0x50
FA_OP_VOC = 0x58
FA_OP_INDOOR_TEMP = 0x60
FA_OP_INDOOR_TEMP_AVG = 0x61
FA_OP_OUTDOOR_TEMP = 0x64
FA_OP_OUTDOOR_TEMP_AVG = 0x65
FA_OP_FILTER_STATUS = 0x70
FA_OP_FILTER_AUX_1 = 0x71
FA_OP_FILTER_AUX_2 = 0x72
FA_OP_ASSIST_WARM = 0x73
FA_OP_AREFACTION = 0x74
FA_OP_PANEL_LOCK = 0x90
FA_OP_FAULT_STATUS = 0xA0
FA_OP_FAULT_CODE = 0xE0
# Compatibility aliases for existing entity consumers.
FA_OP_FAN = FA_OP_SUPPLY_FAN
FA_OP_ROOM_TEMP = FA_OP_INDOOR_TEMP
FA_OP_AUX_HEAT = FA_OP_ASSIST_WARM

# Family 0x18 (P9X-YY background music) CMD 0x10 wire ops.
MUS_OP_ONLINE = 0x01
MUS_OP_POWER = 0x10
MUS_OP_SOURCE = 0x20
MUS_OP_VOLUME = 0x30
MUS_OP_REMOTE = 0x31  # 9159 navigation, 9169 relative volume
MUS_OP_TREBLE = 0x32
MUS_OP_BASS = 0x34
MUS_OP_TCON = 0x35
MUS_OP_EFFECT = 0x36
MUS_OP_MUTE = 0x38
MUS_OP_PLAY_STATE = 0x50
MUS_OP_TRACK = 0x51
MUS_OP_PLAY_MODE = 0x53
MUS_OP_TITLE = 0x56
MUS_OP_LINKAGE = 0x60

# Family 0x19 (RGBW color light, FUN_080258d4) CMD 0x10 wire ops.
RGBW_OP_RGB = 0x00         # 3B RGB at DATA[19..21]
RGBW_OP_TWO_BYTE = 0x02    # 2B CCT/value at DATA[20..21] (sel=0x10 verified!)
RGBW_OP_BRIGHTNESS = 0x03  # 1B white/brightness at DATA[21]
RGBW_OP_MODE = 0x20        # 1B mode at DATA[21]
RGBW_OP_CCT = 0xA0         # RX compatibility only

# Family 0x21 motor / family 0x22 legacy electric lock.
CURTAIN_OP_LEGACY = 0x00
CURTAIN_OP_POSITION = 0x10
CURTAIN_OP_TILT = 0x20
CURTAIN_OP_LIGHT = 0x03
CURTAIN_OP_DRY = 0x04
CURTAIN_OP_AIR_DRY = 0x05
CURTAIN_OP_DISINFECT = 0x06
CURTAIN_OP_ANION = 0x07
CURTAIN_OP_QUERY = 0x90    # 7B RS-485 route status probe (FUN_08027214)

LOCK_OP_POWER = 0x10
LOCK_OP_EVENT = 0x30
LOCK_OP_CANCEL_ALARM = 0x40
LOCK_OP_ONLINE = 0x01
LOCK_OP_ERROR = 0x90

# Family 0x31 (Security / binary sensors)
SEC_OP_STATE = 0x00
SEC_OP_ARM = 0x03
SEC_OP_ALARM = 0x04
SEC_OP_DOOR_EVENT = 0x05
SEC_OP_BATTERY = 0x10
SEC_OP_TX_BATTERY_FAULT = 0x20
SEC_OP_TAMPER = 0x50
SEC_OP_RSSI = 0x60
SEC_CFG_SENSITIVITY = 0xA2

# Family 0x39 power detection wire ops.
METER_OP_ONLINE = 0x10
METER_OP_VALVE = 0x21
METER_OP_LEAK = 0x22
METER_OP_POWER = 0x01
METER_OP_ENERGY = 0x02
METER_OP_VOLTAGE = 0x03
METER_OP_CURRENT = 0x04
METER_OP_FREQUENCY = 0x05
METER_OP_REACTIVE = 0x06
METER_OP_APPARENT = 0x07
METER_OP_POWER_FACTOR = 0x08
METER_OP_COMM_FAULT = 0xE0
METER_OP_OVERLOAD = 0xE1
METER_OP_PROTECTION = 0xE2
METER_OP_STATUS = 0xE3

_METER_SCALED_OPS = (
    METER_OP_POWER, METER_OP_VOLTAGE, METER_OP_CURRENT, METER_OP_FREQUENCY,
    METER_OP_REACTIVE, METER_OP_APPARENT, METER_OP_POWER_FACTOR, 0x20,
)
_METER_SWITCH_OPS = (METER_OP_ONLINE, METER_OP_VALVE, METER_OP_LEAK)

# 0x20 is a query, never an acknowledgement or a device state.
_STATE_SUBCMDS = frozenset({0x11, 0x21, 0x81})


def checksum_5a(cmd: int, data: bytes = b"") -> int:
    """Compute P9S 5A-A5 checksum: (0xFF - sum(CMD + DATA)) & 0xFF."""
    return (0xFF - ((cmd & 0xFF) + sum(data))) & 0xFF


def build_5a(seq: int, cmd: int, data: bytes = b"") -> bytes:
    """Encode a short 5A frame. Live calls pass 0 for the high length byte.

    Keep the historical seq argument for replay of captures and test fixtures.
    Ebrain-Host reads bytes 2..3 as a big-endian unsigned body length.
    """
    data = bytes(data)
    length = 1 + len(data)
    if length > 0xFF:
        raise ValueError(f"5A-A5 frame too long: {length}")
    return (
        H5
        + bytes((seq & 0xFF, length, cmd & 0xFF))
        + data
        + bytes((checksum_5a(cmd, data),))
        + T5
    )


def _parse_tid(tid_hex: str) -> bytes:
    tid = bytes.fromhex(tid_hex.replace(" ", "").replace(":", "").replace("-", ""))
    if len(tid) != 8:
        raise ValueError(f"terminal ID must be 8 bytes, got {len(tid)}")
    return tid


def normalize_tid(tid: str) -> str:
    """Use the same eight bytes for routing, bindings, ACKs and wire data."""
    return _parse_tid(tid).hex().upper()


def _parse_panel_id_4(panel_id: str | None) -> bytes:
    """Parse Application panelID (4 bytes) or accept an 8-byte terminal ID prefix."""
    raw = (panel_id or "").replace(" ", "").replace(":", "").replace("-", "")
    if not raw:
        return b"\x00\x00\x00\x00"
    try:
        data = bytes.fromhex(raw)
    except ValueError as err:
        raise ValueError(f"panel_id must be hex, got {panel_id!r}") from err
    if len(data) < 4:
        raise ValueError(f"panel_id must be at least 4 bytes, got {len(data)}")
    return data[:4]


def _signed16(raw: int) -> int:
    raw &= 0xFFFF
    return raw - 0x10000 if raw & 0x8000 else raw


def _signed_10(raw: int) -> float:
    """Application.dll signed 16-bit temperature encoding (x10)."""
    return round(_signed16(raw) / 10.0, 1)


def _meter_scaled(attr: bytes) -> tuple[float, int, int] | None:
    """Decode Application 0x39 compact/extended value.

    Layout: [metric, meta, value(3B)...]. meta high nibble is the number of
    decimal places; meta low nibble is sign (power) or phase index (V/A).
    """
    if len(attr) < 4:
        return None
    meta = attr[1]
    scale = (meta >> 4) & 0x0F
    index = meta & 0x0F
    value_bytes = attr[2:5] if len(attr) >= 5 else attr[2:]
    raw = int.from_bytes(value_bytes, "big")
    if scale > 9:  # PowerDetectionFbk expects a decimal digit.
        return None
    divisor = 10 ** scale
    return round(raw / divisor, 4), index, raw


def build_cmd02_challenge(
    seq: int = 0,
    challenge: bytes = b"\x01\x02\x03\x04\x05\x06",
) -> bytes:
    """CMD 0x02: 6-byte auth challenge (LEN=7)."""
    if len(challenge) != 6:
        raise ValueError("CMD 0x02 challenge must be exactly 6 bytes")
    return build_5a(seq, 0x02, challenge)


def build_cmd05_login_ok(seq: int = 0) -> bytes:
    """CMD 0x05: Login ACK (DATA=0x01). Zeroes RAM present flags & starts ~30s RS-485 F0 sweep."""
    return build_5a(seq, 0x05, b"\x01")


def build_cmd0a_bind(tid_hex: str, seq: int = 0, *, online: bool = True) -> bytes:
    """CMD 0x0A: Bind/activate terminal in RAM table 0x200076AD (present=1)."""
    tid = _parse_tid(tid_hex)
    return build_5a(seq, 0x0A, tid + b"\x00\x00" + (b"\x01" if online else b"\x00"))


def build_cmd06_heartbeat_ack(seq: int) -> bytes:
    """Alternate ACK on 1.29.1. F9 is the data byte, followed by checksum 00."""
    return build_5a(seq, 0x06, b"\xf9")


def build_ebrain_heartbeat_ack() -> bytes:
    """HeartBeatCommand replies with a one-byte body. F9 is the checksum."""
    return build_5a(0, 0x06)


def build_cmd16_heartbeat_ack(seq: int, *, short: bool = False) -> bytes:
    """Both forms put E9 immediately after CMD16 on FW 1.29.1.

    In the short form E9 is the checksum. Keep the field-tested data
    byte plus checksum 00 by default. The client adapts per gateway.
    """
    return build_5a(seq, 0x16, b"" if short else b"\xe9")


def build_cmdfe_discovery(
    coord_id_hex: str,
    *,
    enable: bool = True,
    seq: int = 0,
) -> bytes:
    """CMD 0xFE with host coord_id: toggles RAM *0x200001C6 (0x11=open, 0x10=close)."""
    cid = _parse_tid(coord_id_hex)
    code = b"\x11" if enable else b"\x10"
    return build_5a(seq, 0xFE, cid + b"\x00\x00\x00" + code)


def build_cmd08_time_sync(
    seq: int,
    coord_id_hex: str,
    dt: datetime | None = None,
) -> bytes:
    """AttributeAct.SyncDateTime: CMD 08/3, big-endian year and Sunday = 0."""
    cid = _parse_tid(coord_id_hex)
    now = dt if dt is not None else datetime.now()
    if not (1970 <= now.year <= 2099):
        raise ValueError(f"P9S year must be 1970..2099, got {now.year}")
    weekday = now.isoweekday() % 7
    payload = now.year.to_bytes(2, "big") + bytes(
        (now.month, now.day, weekday, now.hour, now.minute, now.second)
    )
    return build_5a(seq, 0x08, cid + b"\x00\x03\x08" + payload)


def clock_year_order(payload: bytes) -> str | None:
    """Choose only from plausible wall dates. Zero-initialized RTCs tell us nothing."""
    if len(payload) != 8:
        return None
    for order in ("big", "little"):
        year = int.from_bytes(payload[:2], order)
        if not 1970 <= year <= 2099:
            continue
        try:
            datetime(year, payload[2], payload[3], *payload[5:8])
        except ValueError:
            continue
        return order
    return None


def decode_p9s_datetime(payload: bytes) -> dict[str, int] | None:
    """Decode P9S 8-byte datetime payload from CMD 0x07 sub 3."""
    if len(payload) < 8:
        return None
    year = int.from_bytes(payload[:2], clock_year_order(payload[:8]) or "big")
    return {
        "year": year,
        "month": payload[2],
        "day": payload[3],
        "weekday": payload[4],
        "hour": payload[5],
        "minute": payload[6],
        "second": payload[7],
    }


def panel_rgb_8to7(r: int, g: int, b: int) -> tuple[int, int, int]:
    """Scale UI 8-bit RGB (0..255) to K8pro hardware 7-bit PWM (0..127)."""
    return (
        max(0, min(127, int(round(max(0, min(255, int(r))) * 127 / 255)))),
        max(0, min(127, int(round(max(0, min(255, int(g))) * 127 / 255)))),
        max(0, min(127, int(round(max(0, min(255, int(b))) * 127 / 255)))),
    )


def panel_rgb_7to8(r7: int, g7: int, b7: int) -> tuple[int, int, int]:
    """Scale K8pro hardware 7-bit PWM (0..127) to UI 8-bit RGB (0..255)."""
    return (
        max(0, min(255, int(round(max(0, min(127, int(r7))) * 255 / 127)))),
        max(0, min(255, int(round(max(0, min(127, int(g7))) * 255 / 127)))),
        max(0, min(255, int(round(max(0, min(127, int(b7))) * 255 / 127)))),
    )


def build_cmd10_panel_cfg(
    seq: int,
    target_tid_hex: str,
    wire_op: int,
    payload12: bytes,
) -> bytes:
    """CMD 0x10 sel=0x0F fam=0x62 (31-byte DATA, LEN=0x20): K8pro panel display rule write.

    Firmware & live-verified (frame_5a_parser L20222 + FUN_0800adf4):
      DATA = 00 + target_tid[8] + 00 00 00 00 + 0F 62 00 00 01 + wire_op + payload12[12]
    """
    if len(payload12) != 12:
        raise ValueError(f"panel cfg payload must be 12 bytes, got {len(payload12)}")
    tid = _parse_tid(target_tid_hex)
    data = (
        b"\x00"
        + tid
        + b"\x00\x00\x00\x00\x0f\x62\x00\x00\x01"
        + bytes((wire_op & 0xFF,))
        + bytes(payload12)
    )
    return build_5a(seq, 0x10, data)


def build_cmd10_panel_show_item(
    seq: int,
    tid_hex: str,
    item: int,
    enabled: bool,
) -> bytes:
    """CMD 0x10 sel=0x0F fam=0x62 op=0xA1: Toggle per-K8pro screen item (1=Power, 3=Temp, 4=Time)."""
    if item not in (PANEL_ITEM_POWER, PANEL_ITEM_TEMP, PANEL_ITEM_TIME):
        raise ValueError(f"unsupported K8pro show item: {item} (expected 1, 3, or 4)")
    payload = bytes((0x01 if enabled else 0x02, item)) + b"\x00" * 10
    return build_cmd10_panel_cfg(seq, tid_hex, PANEL_OP_SHOW_ITEM, payload)


def build_cmd10_panel_night_mode(
    seq: int,
    coord_id_hex: str,
    mode: int,
) -> bytes:
    """CMD 0x10 sel=0x0F fam=0x62 op=0xA3: Global panel night/indicator display rule (0/1/2/4)."""
    if mode not in PANEL_NIGHT_MODE_MAP:
        raise ValueError(f"unsupported K8pro night mode: {mode} (expected 0, 1, 2, or 4)")
    payload = bytes((0x00, mode)) + b"\x00" * 10
    return build_cmd10_panel_cfg(seq, coord_id_hex, PANEL_OP_NIGHT_MODE, payload)


def build_cmd10_panel_color(
    seq: int,
    coord_id_hex: str,
    wire_op: int,
    r: int,
    g: int,
    b: int,
    *,
    is_7bit: bool = False,
) -> bytes:
    """CMD 0x10 sel=0x0F fam=0x62 op=0xA4 (backlight) / 0xA5 (indicator): Global panel RGB color."""
    if wire_op not in (PANEL_OP_BG_COLOR, PANEL_OP_IND_COLOR):
        raise ValueError(f"panel color wire_op must be 0xA4 or 0xA5, got 0x{wire_op:02X}")
    if is_7bit:
        r7 = max(0, min(127, int(r)))
        g7 = max(0, min(127, int(g)))
        b7 = max(0, min(127, int(b)))
    else:
        r7, g7, b7 = panel_rgb_8to7(r, g, b)
    payload = bytes((0x00, r7, g7, b7)) + b"\x00" * 8
    return build_cmd10_panel_cfg(seq, coord_id_hex, wire_op, payload)


def build_cmd10_panel_climate_bind(
    seq: int,
    k8_tid_hex: str,
    climate_type: int,
    target_tid_hex: str,
    route: int,
    *,
    bind: bool = True,
) -> bytes:
    """CMD 0x10 sel=0x0F fam=0x62 op=0xA0 (31-byte DATA, LEN=0x20): Bind/unbind K8pro HVAC screen.

    Firmware-verified (FUN_0800adf4 L9330-9418):
      payload12 = [0x01=bind|0x02=unbind, climate_type(1=AC/2=Floor/3=FreshAir), target_tid[8], route, 0x00]
    """
    return build_cmd10_kswitch_setting(
        seq, k8_tid_hex, 1, PANEL_OP_CLIMATE_BIND, set_cmd=1 if bind else 2,
        mapping_type=climate_type, mapping_sequence=target_tid_hex, mapping_route=route,
    )


def terminal_to_global_ch(hw_type: int | None, physical_num: int | None, channel: int = 1) -> int | None:
    """Convert (hw_type, physical_num, local_channel) -> P9S 1-byte switch global_ch (0x09..0xFE).

    Exact firmware formulas verified across BOTH FUN_08009cb8 (L8083-8173) AND FUN_0801a60c (L27855-27922):
      - P8C (0x000B / 0x0005, phy=1..4, ch=1..8):          slot=phy (1..4)      -> slot*8 + ch (0x09..0x28)
      - Dimmer 4ch (0x0009, phy=1..4, ch=1..4):            slot=0x14+phy        -> slot*4 + ch - 2 (0x53..0x62)
      - P9C 1P breaker (0x001A / 0x000A, phy=1..32, ch=1): slot=0x1E+phy        -> slot + 0x44 (0x63..0x82)
      - P9C 3P breaker (0x001B / 0x000C, phy=1..4, ch=1):  slot=0x3E+phy        -> slot + 0x44 (0x83..0x86)
      - RGBW 2ch (0x000D, phy=1..4, ch=1..4):              slot=0x42+phy        -> slot*4 + ch - 0x86 (0x87..0x96)
      - Dimmer 8ch (0x000E, phy=1..4, ch=1..8):            slot=0x46+phy        -> slot*8 + ch - 0x1A2 (0x97..0xB6)
      - Switch 3ch (0x0007, phy=1..24, ch=1..3):           slot=0x61+phy        -> slot*3 + ch - 0x70 (0xB7..0xFE)
    """
    if hw_type is None or physical_num is None:
        return None
    phy = int(physical_num)
    ch = int(channel)
    if hw_type in (HW_TYPE_P8C, HW_TYPE_RELAY_8CH_A):
        if 1 <= phy <= 4 and 1 <= ch <= 8:
            return phy * 8 + ch
        return None
    if hw_type == HW_TYPE_DIMMER_4CH:
        if 1 <= phy <= 4 and 1 <= ch <= 4:
            return (0x14 + phy) * 4 + ch - 2
        return None
    if hw_type in (HW_TYPE_P9C, HW_TYPE_BREAKER_A):
        if 1 <= phy <= 32 and ch == 1:
            return (0x1E + phy) + 0x44
        return None
    if hw_type in (HW_TYPE_P9C_3P, HW_TYPE_BREAKER_C):
        if 1 <= phy <= 4 and ch == 1:
            return (0x3E + phy) + 0x44
        return None
    if hw_type == HW_TYPE_RGBW_2CH:
        if 1 <= phy <= 4 and 1 <= ch <= 4:
            return (0x42 + phy) * 4 + ch - 0x86
        return None
    if hw_type == HW_TYPE_DIMMER_8CH:
        if 1 <= phy <= 4 and 1 <= ch <= 8:
            return (0x46 + phy) * 8 + ch - 0x1A2
        return None
    if hw_type == HW_TYPE_SWITCH_3CH:
        if 1 <= phy <= 24 and 1 <= ch <= 3:
            return (0x61 + phy) * 3 + ch - 0x70
        return None
    return None


def _validate_panel_gesture(gesture: int) -> int:
    g = int(gesture)
    if g not in (1, 2, 3, 4, PANEL_GESTURE_RELEASE):
        raise ValueError(f"panel gesture must be 1..4 or 0xF0, got {gesture}")
    return g


def build_cmd10_panel_key_cmd(
    seq: int,
    target_tid_hex: str,
    op: int,
    target_type: int,
    arg1: int,
    arg2: int,
    key_num: int,
    gesture: int,
) -> bytes:
    """CMD 0x10 sel=0x0F fam=0x61 sub=0x00 (23-byte DATA, LEN=0x18): Panel key binding write.

    Firmware-verified (frame_5a_parser L20194 + cmd10_e1_handler L12619 + FUN_08009cb8 L7784-8293):
      DATA = 00 + tid[8] + 00 00 00 00 + 0F 61 00 00 + op + target_type + arg1 + arg2 + key_num + gesture
    """
    tid = _parse_tid(target_tid_hex)
    data = (
        b"\x00"
        + tid
        + b"\x00\x00\x00\x00\x0f\x61\x00\x00"
        + bytes(
            (
                op & 0xFF,
                target_type & 0xFF,
                arg1 & 0xFF,
                arg2 & 0xFF,
                key_num & 0xFF,
                gesture & 0xFF,
            )
        )
    )
    return build_5a(seq, 0x10, data)


def build_cmd10_panel_key_bind(
    seq: int,
    k8_tid_hex: str,
    target_type: int,
    target_arg1: int,
    target_arg2: int,
    key_num: int,
    gesture: int = PANEL_GESTURE_SINGLE,
) -> bytes:
    """Direct bind K8pro physical key (1..10) + gesture (1..4/0xF0) -> P9S flash 0x50000."""
    if not (1 <= int(key_num) <= 10):
        raise ValueError(f"K8pro key_num must be 1..10, got {key_num}")
    if target_type not in PANEL_TARGET_TYPE_MAP:
        raise ValueError(f"unsupported panel target_type: 0x{int(target_type):02X}")
    g = _validate_panel_gesture(gesture)
    return build_cmd10_panel_key_cmd(
        seq,
        k8_tid_hex,
        PANEL_BIND_OP_BIND,
        target_type,
        target_arg1,
        target_arg2,
        int(key_num),
        g,
    )


def build_cmd10_panel_key_unbind(
    seq: int,
    k8_tid_hex: str,
    key_num: int,
    gesture: int = PANEL_GESTURE_SINGLE,
) -> bytes:
    """Unbind/clear K8pro physical key (1..10) + gesture from P9S flash 0x50000 (writes 0x00000000).

    Note: target_type=0x30 guarantees FUN_08009cb8 reaches LAB_0800a0c4 -> L8274 (iVar19=0) -> flash write.
    """
    if not (1 <= int(key_num) <= 10):
        raise ValueError(f"K8pro key_num must be 1..10, got {key_num}")
    g = _validate_panel_gesture(gesture)
    return build_cmd10_panel_key_cmd(
        seq,
        k8_tid_hex,
        PANEL_BIND_OP_UNBIND,
        PANEL_TARGET_HA_EVENT,
        0x00,
        0x00,
        int(key_num),
        g,
    )


def build_cmd10_panel_key_learn_start(
    seq: int,
    target_tid_hex: str,
    target_type: int,
    target_arg1: int = 0,
    target_arg2: int = 0,
) -> bytes:
    """Start P9S ~30s interactive button learning mode (key_num=0, op=0x01).

    For target_type=0x10 (switch/light): pass target device TID + local channel in target_arg1.
    For target_type=0x20 (curtain), 0x30 (HA event), 0x60 (local scene): pass P9S slot-0 host_tid!
    """
    if target_type not in PANEL_TARGET_TYPE_MAP:
        raise ValueError(f"unsupported panel target_type: 0x{int(target_type):02X}")
    return build_cmd10_panel_key_cmd(
        seq,
        target_tid_hex,
        PANEL_BIND_OP_BIND,
        target_type,
        target_arg1,
        target_arg2,
        0x00,
        0x00,
    )


def build_cmd10_panel_key_learn_cancel(
    seq: int,
    host_tid_hex: str,
) -> bytes:
    """Cancel active P9S button learning mode (target=host_tid slot-0, op=0x04, target_type=0x30)."""
    return build_cmd10_panel_key_cmd(
        seq,
        host_tid_hex,
        PANEL_BIND_OP_CANCEL_LEARN,
        PANEL_TARGET_HA_EVENT,
        0x00,
        0x00,
        0x00,
        0x00,
    )


def build_cmd10_panel_key_led(
    seq: int,
    k8_tid_hex: str,
    key_num: int,
    on: bool,
) -> bytes:
    """CMD 0x10 sel=0x0F fam=0x61 sub=0x03 (26-byte DATA, LEN=0x1B): Toggle K8pro button LED indicator.

    Firmware-verified (frame_5a_parser L20196 + high_level_action_dispatch L27594-27615):
      DATA = 00 + k8_tid[8] + 00 00 00 00 + 0F 61 00 03 + key_num + 01 + 00*6 + (01|00)
    """
    if not (1 <= int(key_num) <= 10):
        raise ValueError(f"K8pro key_num must be 1..10, got {key_num}")
    tid = _parse_tid(k8_tid_hex)
    data = (
        b"\x00"
        + tid
        + b"\x00\x00\x00\x00\x0f\x61\x00\x03"
        + bytes((int(key_num) & 0xFF, 0x01, 0, 0, 0, 0, 0, 0, 0x01 if on else 0x00))
    )
    return build_5a(seq, 0x10, data)


def build_cmd10_payload(
    seq: int,
    tid_hex: str,
    sel: int,
    family: int,
    route: int,
    payload: bytes,
    *,
    retain: int = 0x0000,
) -> bytes:
    """Build CMD 0x10 with an arbitrary post-route payload.

    ThinkHome.Application.dll emits several layouts longer than the classic
    four-byte d18..d21 payload (for example D1 00 00 00 <state>).  The P9S
    command payload is therefore kept variable-length here.
    """
    tid = _parse_tid(tid_hex)
    data = (
        b"\x00"
        + tid
        + b"\x00\x00\x00\x00"
        + bytes((sel & 0xFF, family & 0xFF, (retain >> 8) & 0xFF, retain & 0xFF, route & 0xFF))
        + bytes(payload)
    )
    return build_5a(seq, 0x10, data)


def build_cmd10_raw(
    seq: int,
    tid_hex: str,
    sel: int,
    family: int,
    route: int,
    d18: int = 0,
    d19: int = 0,
    d20: int = 0,
    d21: int = 0,
) -> bytes:
    """Universal four-byte CMD 0x10 builder for any P9S family/selector."""
    return build_cmd10_payload(
        seq,
        tid_hex,
        sel,
        family,
        route,
        bytes((d18 & 0xFF, d19 & 0xFF, d20 & 0xFF, d21 & 0xFF)),
    )


def build_cmd10_single_power(
    seq: int,
    tid_hex: str,
    channel: int,
    on: bool,
) -> bytes:
    """CMD 0x10: Single-power ON/OFF for P8C/P9C/relay modules (family 0x11, CH 1..64)."""
    if not (1 <= channel <= 64):
        raise ValueError(f"channel must be 1..64, got {channel}")
    return build_cmd10_raw(seq, tid_hex, 0x10, FAM_SWITCH, channel, 0, 0, 0xF0, 0xFF if on else 0x00)


def build_cmd10_dimmer(
    seq: int,
    tid_hex: str,
    channel: int,
    op: int,
    value: int,
) -> bytes:
    """CMD 0x10: Dimmer / CCT / DALI control (family 0x12, CH 1..64)."""
    if not (1 <= channel <= 64):
        raise ValueError(f"dimmer channel must be 1..64, got {channel}")
    if op in (DIM_OP_CCT, DIM_OP_GROUP_CCT):
        return build_cmd10_payload(
            seq,
            tid_hex,
            0x10,
            FAM_DIMMER,
            channel,
            bytes((0x00, 0x00, op & 0xFF, (value >> 8) & 0xFF, value & 0xFF)),
        )
    return build_cmd10_raw(seq, tid_hex, 0x10, FAM_DIMMER, channel, 0, 0, op, value)


def build_cmd10_ac(
    seq: int,
    tid_hex: str,
    route: int,
    op: int,
    value: int,
) -> bytes:
    """CMD 0x10: P9X-KT central AC / VRF control (family 0x15)."""
    if not (1 <= route <= 64):
        raise ValueError(f"AC route must be 1..64, got {route}")
    return build_cmd10_raw(seq, tid_hex, 0x10, FAM_AC, route, 0, 0, op, value)


def build_cmd10_floor_heat(
    seq: int,
    tid_hex: str,
    route: int,
    op: int,
    value: int,
) -> bytes:
    """CMD 0x10: P9X-DN central floor heating control (family 0x16, op=0x04 wire-inverted)."""
    if not (1 <= route <= 64):
        raise ValueError(f"floor heat route must be 1..64, got {route}")
    if not (0 <= value <= 0xFFFF):
        raise ValueError(f"floor heat value must be 0..65535, got {value}")
    return build_cmd10_raw(
        seq, tid_hex, 0x10, FAM_FLOOR_HEAT, route, 0, op, (value >> 8) & 0xFF, value & 0xFF
    )


def build_cmd10_fresh_air(
    seq: int,
    tid_hex: str,
    route: int,
    op: int,
    value: int,
) -> bytes:
    """CMD 0x10: P9X-XF central fresh air / ERV control (family 0x17)."""
    if not (1 <= route <= 64):
        raise ValueError(f"fresh air route must be 1..64, got {route}")
    if not (0 <= value <= 0xFFFF):
        raise ValueError(f"fresh air value must be 0..65535, got {value}")
    return build_cmd10_raw(
        seq, tid_hex, 0x10, FAM_FRESH_AIR, route, 0, op, (value >> 8) & 0xFF, value & 0xFF
    )


def build_cmd10_music(
    seq: int,
    tid_hex: str,
    route: int,
    op: int,
    value: int,
) -> bytes:
    """CMD 0x10: P9X-YY multi-zone background music control (family 0x18)."""
    if not (1 <= route <= 64):
        raise ValueError(f"music route must be 1..64, got {route}")
    return build_cmd10_raw(seq, tid_hex, 0x10, FAM_MUSIC, route, 0, 0, op, value)


def build_cmd10_rgbw(
    seq: int,
    tid_hex: str,
    route: int,
    op: int,
    b0: int = 0,
    b1: int = 0,
    b2: int = 0,
) -> bytes:
    """CMD 0x10: RGBW color light control (family 0x19, FUN_080258d4).

    - op=0x00: 3B RGB at DATA[19..21] = (r, g, b)
    - op=0x02: 2B CCT/value at DATA[20..21] = (0, hi, lo)
    - op=0x03: 1B brightness at DATA[21] = (0, 0, bri)
    - op=0x20: 1B mode at DATA[21] = (0, 0, mode)
    """
    if not (1 <= route <= 64):
        raise ValueError(f"RGBW route must be 1..64, got {route}")
    return build_cmd10_raw(seq, tid_hex, 0x10, FAM_RGBW, route, op, b0, b1, b2)


def build_cmd10_f1_lock(seq: int, tid_hex: str, *, unlock: bool) -> bytes:
    """Application D1 terminal-lock setting (sel=0x0F fam=0x91).

    Kept under its historical name for callers that explicitly opt in to the
    F1/0x91 compatibility path.  The payload matches Application.dll's
    SystemBaseSetAct.lockSetting: D1 00 00 00 <status>.
    """
    return build_cmd10_payload(
        seq,
        tid_hex,
        0x0F,
        FAM_SYSTEM_BASE,
        1,
        bytes((0xD1, 0x00, 0x00, 0x00, 1 if unlock else 0)),
    )


def build_cmd10_curtain(
    seq: int,
    tid_hex: str,
    route: int,
    value: int,
    *,
    op: int = CURTAIN_OP_POSITION,
) -> bytes:
    """CMD 0x10: P9X-CL motorized curtain / blind control (family 0x21)."""
    if not (1 <= route <= 64):
        raise ValueError(f"curtain route must be 1..64, got {route}")
    return build_cmd10_raw(seq, tid_hex, 0x10, FAM_CURTAIN, route, 0, 0, op, value)


def build_cmd10_keypad_scene(
    seq: int,
    tid_hex: str,
    family: int,
    channel: int,
    op: int = 0x01,
    param: int = 0x00,
) -> bytes:
    """CMD 0x10: 10ch/15ch keypad/scene trigger (family 0x41/0x51, FUN_08026b38).

    Firmware verified (frame_5a_parser L20356 & L20386): DATA[20]=param, DATA[21]=op (0x01|0x02).
    """
    if family not in (FAM_KEYPAD_10, FAM_KEYPAD_15):
        raise ValueError(f"keypad scene family must be 0x41 or 0x51, got 0x{family:02X}")
    if not (1 <= channel <= 64):
        raise ValueError(f"keypad channel must be 1..64, got {channel}")
    return build_cmd10_raw(seq, tid_hex, 0x10, family, channel, 0, 0, param, op)


def build_cmd10_query(
    seq: int,
    tid_hex: str,
    family: int,
    route: int = 1,
    op: int = 0,
) -> bytes:
    """CMD 0x10 active query/search, following the Application.dll layouts.

    Only expose query layouts handled by the P9S TCP dispatcher.
    - 0x21 curtain: sel=0x10, op=0x90 (RS-485 status probe)
    - 0x22 legacy lock: sel=0x20, route, 00 00 10 00
    - 0x39 meter: sel=0x20, route, <op> 00 00 00 00 (Application defaults op=0x02)
    - 0x62 panel sync: sel=0x20, route, <op> 00 00 00 00
    """
    if not (1 <= route <= 64):
        raise ValueError(f"query route must be 1..64, got {route}")
    if family == FAM_CURTAIN:
        return build_cmd10_curtain(seq, tid_hex, route, 0, op=CURTAIN_OP_QUERY)
    if family == FAM_LEGACY_LOCK:
        return build_cmd10_payload(seq, tid_hex, 0x20, family, route, b"\x00\x00\x10\x00")
    if family == FAM_METER:
        probe = 0x02 if op == 0 else op
        return build_cmd10_payload(seq, tid_hex, 0x20, family, route, bytes((probe, 0, 0, 0, 0)))
    if family == FAM_PANEL_SYNC:
        return build_cmd10_payload(seq, tid_hex, 0x20, family, route, bytes((op, 0, 0, 0, 0)))
    raise ValueError(f"active query not supported for family 0x{family:02X}")


def build_cmd10_dimmer_config(
    seq: int,
    tid_hex: str,
    channel: int,
    setting: int,
    value: int = 0,
    *,
    action: int = 0,
) -> bytes:
    """Family 0x12 settings using Application AdjustRelayAct layouts.

    setting is 0xA0 (period), 0xA1 (min), 0xA2 (max), 0xA3 (curve),
    0xA4 (CCT), or 0xA5 (fade rate).
    """
    if not (1 <= channel <= 64):
        raise ValueError(f"dimmer channel must be 1..64, got {channel}")
    if setting not in range(0xA0, 0xA6):
        raise ValueError("unsupported dimmer setting")
    if setting == 0xA3:
        payload = bytes((0x00, 0x00, setting, action, value))
    else:
        if not (0 <= value <= 0xFFFF):
            raise ValueError(f"dimmer setting value must be 0..65535, got {value}")
        payload = bytes((0x00, 0x00, setting, (value >> 8) & 0xFF, value & 0xFF))
    sel = 0x10 if setting == 0xA4 else 0x0F
    return build_cmd10_payload(seq, tid_hex, sel, FAM_DIMMER, channel, payload)


def build_cmd10_dimmer_group(
    seq: int,
    tid_hex: str,
    group: int,
    kind: str | int,
    value: int,
) -> bytes:
    """Family 0x12 light-group control (Application SettingAct G branch).

    kind: 'brightness'/'ab' (0xAB) or 'cct'/'ac' (0xAC).
    """
    if not (1 <= group <= 64):
        raise ValueError(f"dimmer group must be 1..64, got {group}")
    if isinstance(kind, str):
        normalized = kind.strip().lower()
        if normalized in ("brightness", "bri", "ab", "0xab"):
            op = DIM_OP_GROUP_BRIGHTNESS
        elif normalized in ("cct", "color_temp", "ac", "0xac"):
            op = DIM_OP_GROUP_CCT
        else:
            raise ValueError(f"unsupported dimmer group kind: {kind}")
    else:
        op = int(kind)
    if op == DIM_OP_GROUP_BRIGHTNESS:
        if not (0 <= value <= 0xFF):
            raise ValueError("dimmer group brightness must be 0..255")
        payload = bytes((0x00, 0x00, op, value & 0xFF))
    elif op == DIM_OP_GROUP_CCT:
        if not (0 <= value <= 0xFFFF):
            raise ValueError("dimmer group CCT must be 0..65535")
        payload = bytes((0x00, 0x00, op, (value >> 8) & 0xFF, value & 0xFF))
    else:
        raise ValueError(f"unsupported dimmer group op: 0x{op:02X}")
    return build_cmd10_payload(seq, tid_hex, 0x10, FAM_DIMMER, group, payload)


def build_cmd10_color_period(seq: int, tid_hex: str, route: int, seconds: float) -> bytes:
    """Family 0x19 AdjustColorLightAct.ActionPeriodAdjust (A0 00 00 <u16>)."""
    if not (1 <= route <= 64):
        raise ValueError(f"RGBW route must be 1..64, got {route}")
    scaled = int(round(float(seconds) * 10.0))
    if not (0 <= scaled <= 0xFFFF):
        raise ValueError("color period out of range")
    payload = bytes((0xA0, 0x00, 0x00, (scaled >> 8) & 0xFF, scaled & 0xFF))
    return build_cmd10_payload(seq, tid_hex, 0x0F, FAM_RGBW, route, payload)


def build_cmd10_music_tcon(
    seq: int, tid_hex: str, route: int, action: int, value: int
) -> bytes:
    """Family 0x18 AudioMusicAct.ControlTcon: 00 value 35 action."""
    if not (1 <= route <= 64):
        raise ValueError(f"music route must be 1..64, got {route}")
    return build_cmd10_payload(
        seq,
        tid_hex,
        0x10,
        FAM_MUSIC,
        route,
        bytes((0x00, value & 0xFF, MUS_OP_TCON, action & 0xFF)),
    )


def build_cmd10_curtain_legacy(
    seq: int, tid_hex: str, route: int, action: int
) -> bytes:
    """Family 0x21 legacy motor command: 0=stop, 1=open, 2=close."""
    if not (1 <= route <= 64):
        raise ValueError(f"curtain route must be 1..64, got {route}")
    if action not in (0, 1, 2):
        raise ValueError("legacy curtain action must be 0=stop, 1=open, or 2=close")
    return build_cmd10_payload(
        seq, tid_hex, 0x10, FAM_CURTAIN, route, bytes((0x00, 0x00, 0x00, action))
    )


def build_cmd10_curtain_function(
    seq: int, tid_hex: str, route: int, function: int, value: int
) -> bytes:
    """Family 0x21 aux controls: light/aux/angle/position-style op at d20."""
    if not (1 <= route <= 64):
        raise ValueError(f"curtain route must be 1..64, got {route}")
    if function not in (0x03, 0x04, 0x05, 0x06, 0x07, 0x10, 0x20):
        raise ValueError("unsupported curtain function")
    return build_cmd10_payload(
        seq, tid_hex, 0x10, FAM_CURTAIN, route, bytes((0x00, 0x00, function, value))
    )


def build_cmd10_curtain_config(
    seq: int, tid_hex: str, route: int, setting: int, value: int = 0
) -> bytes:
    """Family 0x21 configuration values A0/B0/C0/D0/E0 (5-byte post-route layout)."""
    if not (1 <= route <= 64):
        raise ValueError(f"curtain route must be 1..64, got {route}")
    if setting not in (0xA0, 0xB0, 0xC0, 0xD0, 0xE0) or (setting == 0xA0 and value != 0):
        raise ValueError("invalid curtain setting")
    payload = bytes((0, 0, 0, setting, value))
    return build_cmd10_payload(seq, tid_hex, 0x0F, FAM_CURTAIN, route, payload)


def build_cmd10_legacy_lock(
    seq: int,
    tid_hex: str,
    action: int,
    *,
    route: int = 1,
) -> bytes:
    """ThinkHome.Application family 0x22 legacy wired lock controls.

    action: 0=close, 1=open, 2=emergency_open, 3=cancel_alarm,
            4=set_code, 5=clear_code.
    """
    if not (1 <= route <= 64):
        raise ValueError(f"legacy lock route must be 1..64, got {route}")
    if action in (0, 1, 2):
        return build_cmd10_payload(
            seq,
            tid_hex,
            0x10,
            FAM_LEGACY_LOCK,
            route,
            bytes((0x00, 0x00, LOCK_OP_POWER, action)),
        )
    if action == 3:
        return build_cmd10_payload(
            seq,
            tid_hex,
            0x10,
            FAM_LEGACY_LOCK,
            route,
            bytes((0x00, 0x00, LOCK_OP_CANCEL_ALARM, 0x01)),
        )
    if action in (4, 5):
        code = 0x01 if action == 4 else 0x00
        return build_cmd10_payload(
            seq,
            tid_hex,
            0x0F,
            FAM_LEGACY_LOCK,
            route,
            bytes((0x00, 0x00, 0x00, 0xA0, code)),
        )
    raise ValueError(f"unsupported legacy lock action: {action}")


def build_cmd10_trigger_sensor_cfg(
    seq: int,
    tid_hex: str,
    route: int,
    setting: int,
    value: int | None = None,
) -> bytes:
    """P9S maps A2 to B2; the RS-485 handler rejects A0 (B0)."""
    if not 1 <= route <= 64:
        raise ValueError("trigger sensor route must be 1..64")
    if setting != SEC_CFG_SENSITIVITY:
        raise ValueError("P9S 仅支持触发传感器灵敏度 A2，不支持对码或清码")
    if type(value) is not int or not 0 <= value <= 0xFFFF:
        raise ValueError("an explicit 16-bit sensor setting is required")
    payload = bytes((0, 0, 0, setting)) + value.to_bytes(2, "big")
    return build_cmd10_payload(seq, tid_hex, 0x0F, FAM_SECURITY, route, payload)


def build_cmd10_quantify_sensor_cfg(
    seq: int,
    tid_hex: str,
    route: int,
    setting: int,
    value: int | float | str,
) -> bytes:
    """QuantifySensorAct.SettingCalibration uses signed hundredths."""
    if not 1 <= route <= 64 or setting not in (0x30, 0x31, 0x32, 0x33):
        raise ValueError("invalid quantify sensor route or setting")
    if setting == 0x33:
        try:
            amount = Decimal(str(value))
        except InvalidOperation as err:
            raise ValueError("invalid sensor calibration") from err
        if not amount.is_finite() or not Decimal("-327.68") <= amount <= Decimal("327.67"):
            raise ValueError("sensor calibration must be -327.68..327.67")
        value = round(amount * 100) & 0xFFFF
    if type(value) is not int or not 0 <= value <= 0xFFFF:
        raise ValueError("sensor value must fit in 16 bits")
    if setting == 0x30 and value not in (0, 0xFE, 0xFF):
        raise ValueError("association must be 0, 254 or 255")
    payload = bytes((setting, 0, 0)) + value.to_bytes(2, "big")
    return build_cmd10_payload(seq, tid_hex, 0x0F, FAM_ENV_SENSOR, route, payload)


def build_cmd10_power_detection_power(
    seq: int, tid_hex: str, route: int, on: bool
) -> bytes:
    """Family 0x39 PowerDetectionAct Open/Close: 21 00 00 00 <state>."""
    if not (1 <= route <= 64):
        raise ValueError(f"power detection route must be 1..64, got {route}")
    return build_cmd10_payload(
        seq,
        tid_hex,
        0x10,
        FAM_METER,
        route,
        bytes((METER_OP_VALVE, 0x00, 0x00, 0x00, 0x01 if on else 0x00)),
    )


def build_cmd10_power_detection_cfg(
    seq: int,
    tid_hex: str,
    route: int,
    setting: int,
    value: int,
) -> bytes:
    """Family 0x39 PowerDetectionAct A0-A4 threshold/ratio settings."""
    if not (1 <= route <= 64):
        raise ValueError(f"power detection route must be 1..64, got {route}")
    if setting not in (0xA0, 0xA1, 0xA2, 0xA3, 0xA4):
        raise ValueError(f"unsupported power detection setting: 0x{setting:02X}")
    if not (0 <= value <= 0xFFFF):
        raise ValueError("power detection value must fit in 16 bits")
    payload = bytes((setting, 0x00, 0x00, (value >> 8) & 0xFF, value & 0xFF))
    return build_cmd10_payload(seq, tid_hex, 0x0F, FAM_METER, route, payload)


def build_cmd10_ir_key(
    seq: int, tid_hex: str, family: int, route: int, key_num: int, action: int
) -> bytes:
    """Family 0x41 infrared / 0x51 wireless key execute/learn (1/2)."""
    if family not in (FAM_KEYPAD_10, FAM_KEYPAD_15):
        raise ValueError(f"IR/wireless family must be 0x41 or 0x51, got 0x{family:02X}")
    if not (1 <= route <= 64):
        raise ValueError(f"IR/wireless route must be 1..64, got {route}")
    if action not in (1, 2):
        raise ValueError("remote action must be execute (1) or learn (2)")
    return build_cmd10_payload(
        seq,
        tid_hex,
        0x10,
        family,
        route,
        bytes((0, 0, key_num, action)),
    )


def build_cmd10_system_base_setting(
    seq: int,
    tid_hex: str,
    route: int,
    setting: int,
    value: int = 0,
    *,
    view_type: int = 0,
    brand: int = 0,
    protocol: int = 0,
    model: int = 0,
) -> bytes:
    """Family 0x91 SystemBaseSetAct: D1-D5/DA/DB."""
    if not (1 <= route <= 64):
        raise ValueError(f"system-base route must be 1..64, got {route}")
    if setting == 0xDA:
        payload = bytes((setting, view_type, brand, protocol, model))
    elif setting in (0xD2, 0xD5):
        if not (0 <= value <= 0xFFFF):
            raise ValueError("system-base minute value must fit in 16 bits")
        payload = bytes((setting, 0x00, 0x00, (value >> 8) & 0xFF, value & 0xFF))
    elif setting in (0xD1, 0xD3, 0xD4, 0xDB):
        payload = bytes((setting, 0, 0, 0, value))
    else:
        raise ValueError("unsupported system-base setting")
    return build_cmd10_payload(seq, tid_hex, 0x0F, FAM_SYSTEM_BASE, route, payload)


def _encode_rule_value(value: bytes | bytearray | int | str) -> bytes:
    """P9S stages exactly 18 bytes per item, including a three-byte value."""
    if type(value) is int and 0 <= value <= 0xFFFFFF:
        return value.to_bytes(3, "big")
    if isinstance(value, str):
        value = bytes.fromhex(value.replace(":", " "))
    if not isinstance(value, (bytes, bytearray)) or len(value) != 3:
        raise ValueError("local pattern value must be a 24-bit integer or exactly 3 bytes")
    return bytes(value)


def build_cmd10_local_pattern(
    seq: int,
    coord_tid_hex: str,
    pattern_num: int,
    total: int,
    index: int,
    target_tid_hex: str,
    route_num: int,
    res_type: int,
    key_num: int,
    value: bytes | bytearray | int | str,
    delay_time: int = 0,
) -> bytes:
    """Family 0x92 CoordinatorBaseSetAct.writeLocalPattern.

    Wire layout after the frame envelope:
      0F 92 0000 <patternNum> 10 <total> <index> <target_tid[8]>
      <routeNum> <resType> <keyNum> <value[3]> <delayTime u16BE>
    """
    # FUN_0800a83c first accepts 64, then masks the staging ID to six bits
    # and compares it against the unmasked number. 64 cannot commit.
    if type(pattern_num) is not int or not 1 <= pattern_num <= 63:
        raise ValueError(f"pattern_num must be 1..63, got {pattern_num}")
    if not 1 <= total <= 128:
        raise ValueError(f"pattern item total must be 1..128, got {total}")
    if not 1 <= index <= total:
        raise ValueError(f"pattern item index must be 1..{total}, got {index}")
    if not 1 <= route_num <= 64:
        raise ValueError(f"pattern route must be 1..64, got {route_num}")
    if not 0 <= res_type <= 0xFF:
        raise ValueError(f"pattern res_type must be 0..255, got {res_type}")
    if not 0 <= key_num <= 0xFF:
        raise ValueError(f"pattern key_num must be 0..255, got {key_num}")
    if not 0 <= delay_time <= 0xFFFF:
        raise ValueError(f"pattern delay_time must be 0..65535, got {delay_time}")
    target_tid = _parse_tid(target_tid_hex)
    value_bytes = _encode_rule_value(value)
    payload = (
        bytes((0x10, total, index))
        + target_tid
        + bytes((route_num, res_type, key_num))
        + value_bytes
        + delay_time.to_bytes(2, "big")
    )
    return build_cmd10_payload(seq, coord_tid_hex, 0x0F, FAM_SCENE_PROG, pattern_num, payload)


def panasonic_ir_route_key(key_index: int) -> tuple[int, int]:
    """Match Application InfraredPanasonicAirAct's 1-based key remapping.

    keyIndex 1..25 -> route 6/key 1..25; 26..50 -> route 7/key 1..25, etc.
    """
    idx = int(key_index)
    if not 1 <= idx <= 25 * 59:
        raise ValueError("Panasonic IR key index must be 1..1475")
    route = 6 + (idx - 1) // 25
    key = 1 + (idx - 1) % 25
    if route > 64:
        raise ValueError("Panasonic IR key index maps past route 64")
    return route, key


def build_cmd10_kswitch_state(
    seq: int, tid_hex: str, route: int, key_num: int, value: int, *, selector: int = 0x10
) -> bytes:
    """Family 0x62 KSwitch state sync/query: key + 3-byte big-endian value."""
    if not (1 <= route <= 64):
        raise ValueError(f"KSwitch route must be 1..64, got {route}")
    if not (0 <= value <= 0xFFFFFF):
        raise ValueError("KSwitch value must fit in 24 bits")
    if selector not in (0x10, 0x21):
        raise ValueError("KSwitch selector must be 0x10 or 0x21")
    payload = bytes((key_num,)) + value.to_bytes(3, "big")
    return build_cmd10_payload(seq, tid_hex, selector, FAM_PANEL_SYNC, route, payload)


def build_cmd10_kswitch_setting(
    seq: int,
    tid_hex: str,
    route: int,
    setting: int,
    *,
    set_cmd: int = 0,
    mapping_type: int = 0,
    mapping_sequence: str = "",
    mapping_route: int = 0,
    param_type: int = 0,
    param_key: int = 0,
    param_value: bytes | str = b"",
    mode: int = 0,
    rgb: tuple[int, int, int] = (255, 255, 255),
) -> bytes:
    """Family 0x62 KSwitchSet A0-A5/setting layouts from Application.dll."""
    if not (1 <= route <= 64):
        raise ValueError(f"KSwitch route must be 1..64, got {route}")
    if setting == 0xA0:
        if set_cmd not in (1, 2) or mapping_type not in PANEL_CLIMATE_TYPE_MAP or not 1 <= mapping_route <= 64:
            raise ValueError("invalid KSwitch binding operation, target type or route")
        seq_bytes = _parse_tid(mapping_sequence)
        if not any(seq_bytes):
            raise ValueError("KSwitch target TID cannot be zero")
        payload = (
            bytes((setting, set_cmd, mapping_type))
            + seq_bytes
            + bytes((mapping_route, 0x00))
        )
    elif setting == 0xA1:
        if set_cmd not in (1, 2) or mapping_type not in (1, 2, 3, 4):
            raise ValueError("invalid KSwitch display command or item")
        payload = bytes((setting, set_cmd, mapping_type)) + b"\x00" * 10
    elif setting == 0xA2:
        raw_value = (
            bytes.fromhex(param_value.replace(" ", "").replace(":", "").replace("-", ""))
            if isinstance(param_value, str)
            else bytes(param_value)
        )
        if not raw_value:
            raise ValueError("KSwitch A2 requires a parameter value")
        payload = bytes((setting, param_type, param_key)) + raw_value + b"\x00\x00"
    elif setting == 0xA3:
        if mode not in PANEL_NIGHT_MODE_MAP:
            raise ValueError("invalid KSwitch night mode")
        payload = bytes((setting, 0x00, mode)) + b"\x00" * 10
    elif setting in (0xA4, 0xA5):
        if len(rgb) != 3 or any(type(c) is not int or not 0 <= c <= 255 for c in rgb):
            raise ValueError("expected three RGB bytes")
        r, g, b = rgb
        payload = bytes((setting, 0x00, r, g, b)) + b"\x00" * 8
    else:
        raise ValueError(f"unsupported KSwitch setting: 0x{setting:02X}")
    return build_cmd10_payload(seq, tid_hex, 0x0F, FAM_PANEL_SYNC, route, payload)


def build_cmd10_wall_switch(
    seq: int,
    tid_hex: str,
    set_cmd: int,
    category: int,
    device_num: int = 0,
    device_key: int = 0,
    switch_num: int = 0,
    switch_act: int = 0,
    *,
    layout: str = "write",
    panel_id: str = "",
    panel_num: int = 0,
) -> bytes:
    """Family 0x61 WallSwitchSet layouts from ThinkHome.Application.dll.

    layout:
      - write:     retain 0000, route=set_cmd, payload=category,devnum,devkey,switchnum,switchact
      - wireless:  retain 0001, same + panelID[4] + panelNum
      - status:    retain 0003, route=switch_num, payload=switchAct,panelID[4],panelNum,00,setCmd
      - setting:   retain 0001, route=set_cmd, payload=category,opt,00*8
    """
    _parse_tid(tid_hex)
    fields = (set_cmd, category, device_num, device_key, switch_num, switch_act, panel_num)
    if any(type(v) is not int or not 0 <= v <= 255 for v in fields):
        raise ValueError("WallSwitchSet fields must be bytes")
    normalized = layout.strip().lower()
    pid = _parse_panel_id_4(panel_id)
    if normalized in ("write", "wireless"):
        payload = bytes((category, device_num, device_key, switch_num, switch_act))
        if normalized == "wireless":
            payload += pid + bytes((panel_num,))
        return build_cmd10_payload(
            seq, tid_hex, 0x0F, FAM_PANEL_BIND, set_cmd, payload,
            retain=0x0001 if normalized == "wireless" else 0,
        )
    if normalized == "status":
        payload = bytes((switch_act,)) + pid + bytes((panel_num, 0, set_cmd))
        return build_cmd10_payload(seq, tid_hex, 0x0F, FAM_PANEL_BIND, switch_num, payload, retain=3)
    if normalized == "setting":
        # FSetCategory and opt/action byte.
        payload = bytes((category, device_num)) + b"\x00" * 8
        return build_cmd10_payload(seq, tid_hex, 0x0F, FAM_PANEL_BIND, set_cmd, payload, retain=1)
    raise ValueError(f"unsupported WallSwitchSet layout: {layout}")


def decode_music_track_title(attr: bytes) -> str | None:
    """AudioMusicFbk title (56) or legacy P9S title (40). Length counts bytes."""
    if len(attr) < 5 or attr[2] not in (0x40, MUS_OP_TITLE):
        return None
    size = attr[3]
    if not size or len(attr) < 4 + size:
        return None
    raw = attr[4 : 4 + size].rstrip(b"\x00")
    if attr[1] == 2:
        return raw.decode("gb2312", errors="replace")
    try:
        return raw.decode("utf-8")
    except UnicodeDecodeError:
        return raw.decode("gb18030", errors="replace")


def decode_px_profile(attr: bytes) -> dict[str, Any]:
    """Resolve a DA configuration report without inferring a physical device."""
    _, resource, brand, protocol, model = attr
    result: dict[str, Any] = {
        "payload_hex": attr[2:].hex().upper(),
        "resource_key": resource,
        "brand_key": brand,
        "protocol_key": protocol,
        "model_key": model,
    }
    record = PX_CATALOG.get((resource, brand, protocol))
    if record:
        class_no, brand_name, protocol_name, models = record
        result.update(product_class=class_no, brand=brand_name, protocol=protocol_name,
                      catalog_models=models.split(",") if models else [])
    return result


def parse_udp1011_beacon(payload: bytes) -> dict[str, str] | None:
    """Parse P9S 20-byte UDP 1011 discovery broadcast."""
    raw = payload
    if len(raw) >= 40 and raw.startswith(b"6116000d01"):
        try:
            raw = bytes.fromhex(raw.decode("ascii").strip())
        except Exception:  # noqa: BLE001
            return None
    if len(raw) == 20 and raw[:5] == b"\x61\x16\x00\x0d\x01" and raw[-2:] == b"\x71\x17":
        ip_str = socket.inet_ntoa(raw[5:9])
        coord_id = raw[9:17].hex().upper()
        return {"ip": ip_str, "coord_id": coord_id}
    return None


@dataclass(frozen=True)
class Frame5A:
    seq: int
    length: int
    cmd: int
    data: bytes
    checksum: int
    raw: bytes


class StreamParser5A:
    """Incremental 5A-A5 stream framer resilient to noise/partial TCP chunks."""

    def __init__(self) -> None:
        self._buf = bytearray()

    def clear(self) -> None:
        self._buf.clear()

    def feed(self, chunk: bytes) -> list[Frame5A]:
        if chunk:
            self._buf.extend(chunk)
        frames: list[Frame5A] = []
        while self._buf:
            idx = self._buf.find(H5)
            if idx < 0:
                if self._buf and self._buf[-1] == 0x5A:
                    del self._buf[:-1]
                else:
                    self._buf.clear()
                break
            if idx > 0:
                del self._buf[:idx]
            if len(self._buf) < 7:
                break
            length = self._buf[3]
            # A 0x18 title can carry 44 bytes in addition to the 21-byte
            # report header. Keep the original limit for other commands.
            max_body = 21 + 44 if self._buf[4] == 0x90 else 0x36
            if length == 0 or length > max_body:
                del self._buf[:1]
                continue
            total = length + 7
            if len(self._buf) < total:
                break
            raw = bytes(self._buf[:total])
            cmd = raw[4]
            data = raw[5 : 4 + length]
            ck = raw[4 + length]
            if raw[-2:] == T5 and ck == checksum_5a(cmd, data):
                frames.append(Frame5A(raw[2], length, cmd, data, ck, raw))
                del self._buf[:total]
                continue
            del self._buf[:1]
        return frames


@dataclass
class PowerMeterState:
    online: bool | None = None
    voltage_v: float | None = None
    current_a: float | None = None
    voltage_l1_v: float | None = None
    voltage_l2_v: float | None = None
    voltage_l3_v: float | None = None
    current_l1_a: float | None = None
    current_l2_a: float | None = None
    current_l3_a: float | None = None
    power_w: float | None = None
    energy_raw: int | None = None
    energy_kwh: float | None = None
    reactive_power_var: float | None = None
    apparent_power_va: float | None = None
    power_factor: float | None = None
    # Kept for backwards compatibility. ThinkHome.Application.dll does not map 0x39/0x06 to temperature.
    temp_c: float | None = None
    frequency_hz: float | None = None
    # Backwards-compatible alias populated together with frequency_hz.
    freq_hz: float | None = None
    online_flag: bool | None = None
    valve_open: bool | None = None
    leak: bool | None = None
    protection: int | None = None  # E2: clear / lower / upper
    protection_value_raw: int | None = None
    operating_status: int | None = None  # E3: normal / standby / warning
    overload: bool | None = None
    overload_value: int | None = None
    comm_fault: bool | None = None
    water_volume_m3: float | None = None
    load_limit_raw: int | None = None
    lower_limit_raw: int | None = None
    upper_limit_raw: int | None = None
    over_limit_action: int | None = None
    meter_ratio: int | None = None
    # Compatibility field; Application.dll family 0x91 D2 is work time, never a power limit.
    power_limit_w: int | None = None


@dataclass
class EnvSensorState:
    temp_c: float | None = None
    humidity_pct: float | None = None
    illuminance_lux: int | None = None
    pm25: int | None = None
    co2: int | None = None
    voc: int | None = None
    hcho: int | None = None
    noise_db: int | None = None
    pm10: int | None = None


@dataclass
class DimmerState:
    online: bool | None = None
    overload: bool | None = None
    on: bool | None = None
    brightness: int | None = None  # 0..100
    cct_kelvin: int | None = None  # 2700..6500
    mode: int | None = None
    last_nonzero_pct: int | None = None


@dataclass
class RGBWState:
    on: bool | None = None
    r: int = 255
    g: int = 255
    b: int = 255
    brightness: int | None = None  # 0..100
    last_nonzero_pct: int | None = None
    cct_kelvin: int | None = None
    mode: int | None = None


def valid_ac_report(route: int, op: int, val: int) -> bool:
    """Positive evidence from a single report, independent of cached state."""
    return 1 <= route <= 64 and val > 0 and op in (
        0x01, AC_OP_POWER, AC_OP_MODE, AC_OP_TARGET_TEMP, AC_OP_ROOM_TEMP
    )


@dataclass
class ClimateZoneState:
    online: bool | None = None
    power_on: bool | None = None
    mode: int | None = None
    fan_speed: int | None = None
    wind_dir: int | None = None
    target_temp_c: float | None = None
    room_temp_c: float | None = None
    error_code: str | None = None
    fault_status: bool | None = None
    valve_on: bool | None = None
    panel_lock: int | None = None
    filter_status: int | None = None
    compressor_on: bool | None = None


@dataclass
class FreshAirState:
    online: bool | None = None
    power_on: bool | None = None
    mode: int | None = None
    fan_speed: int | None = None
    exhaust_fan_speed: int | None = None
    bypass: int | None = None
    aux_heat: bool | None = None
    assist_warm: bool | None = None
    arefaction: bool | None = None
    target_temp_c: float | None = None
    target_hum: int | None = None
    pm25: int | None = None
    voc: int | None = None
    # Kept for compatibility; family 0x17/0x58 is VOC in ThinkHome.Application.dll.
    co2: int | None = None
    room_temp_c: float | None = None
    outdoor_temp_c: float | None = None
    humidity_pct: float | None = None
    outdoor_humidity_pct: float | None = None
    filter_status: int | None = None
    filter_aux_1: int | None = None
    filter_aux_2: int | None = None
    fault_status: bool | None = None
    fault_code: int | None = None
    panel_lock: int | None = None


@dataclass
class MusicZoneState:
    online: bool | None = None
    power_on: bool | None = None
    playback_state: int | None = None
    treble: int | None = None
    bass: int | None = None
    effect: int | None = None
    muted: bool | None = None
    volume: int | None = None  # 0..100
    source: int | None = None
    play_mode: int | None = None
    track_title: str | None = None
    linkage_state: int | None = None


@dataclass
class CurtainState:
    online: bool | None = None
    legacy_state: int | None = None
    position: int | None = None
    tilt: int | None = None
    moving: bool | None = None
    raw_action: int | None = None
    auxiliary: dict[int, int] = field(default_factory=dict)


def _valid_security_value(op: int, val: int) -> bool:
    """SecurityCommand and TriggerSensorFbk domains, before zone discovery."""
    if op in (SEC_OP_STATE, SEC_OP_ARM, SEC_OP_ALARM, SEC_OP_TX_BATTERY_FAULT):
        return val in (0, 1)
    if op in (SEC_OP_DOOR_EVENT, SEC_OP_TAMPER):
        return val in (0, 1, 2)
    if op == SEC_OP_BATTERY:
        return val <= 100 or val in (0xFE, 0xFF)
    return op == SEC_OP_RSSI  # Includes the FD/FE/FF signal sentinels.


@dataclass
class SecurityZoneState:
    triggered: bool | None = None
    armed: bool | None = None
    battery_pct: int | None = None
    battery_low: bool | None = None
    transmitter_battery_fault: bool | None = None
    tamper: bool | None = None
    rssi: int | None = None
    rssi_raw: int | None = None
    event: str | None = None
    event_value: int | None = None
    _active_triggers: dict[int, int] = field(default_factory=dict)

    def update_trigger(self, op: int, val: int) -> None:
        """A clear applies only to its source. Prefer active alarms over door and generic events."""
        if val:
            self._active_triggers[op] = val
        else:
            self._active_triggers.pop(op, None)
        self.triggered = bool(self._active_triggers)
        for source in (SEC_OP_ALARM, SEC_OP_DOOR_EVENT, SEC_OP_STATE):
            if source in self._active_triggers:
                op, val = source, self._active_triggers[source]
                break
        self.event_value = val
        if op == SEC_OP_DOOR_EVENT:
            self.event = {0: "closed", 1: "open", 2: "open_timeout"}.get(val, f"0x{val:02X}")
        elif op == SEC_OP_ALARM:
            self.event = "alarm" if val else None
        else:
            self.event = "triggered" if val else None


@dataclass
class DimmerGroupState:
    confirmed: bool = False
    on: bool | None = None
    brightness: int | None = None
    cct_kelvin: int | None = None
    last_nonzero_pct: int | None = None


@dataclass
class LegacyLockState:
    online: bool | None = None
    locked: bool | None = None
    alarm: bool | None = None
    event: int | None = None
    error_code: int | None = None


@dataclass
class F1LockState:
    locked: bool = True


@dataclass
class KSwitchBinding:
    """HA-side KSwitch panel route -> target climate binding (family 0x62)."""

    panel_tid: str
    panel_route: int
    bound_type: int  # 0=AC (0x15), 1=floor (0x16), 2=fresh air (0x17)
    target_tid: str
    target_route: int
    direct_connection: bool = False
    updated_at: str = ""

    def __post_init__(self) -> None:
        self.panel_tid = normalize_tid(self.panel_tid)
        self.target_tid = normalize_tid(self.target_tid)
        if (not 1 <= self.panel_route <= 64 or not 1 <= self.target_route <= 64
                or self.bound_type not in (0, 1, 2)
                or "0000000000000000" in (self.panel_tid, self.target_tid)):
            raise ValueError("invalid KSwitch binding")

    @property
    def key(self) -> tuple[str, int, int]:
        return self.panel_tid, self.panel_route, self.bound_type

    def to_dict(self) -> dict[str, Any]:
        return {
            "panel_tid": self.panel_tid,
            "panel_route": self.panel_route,
            "bound_type": self.bound_type,
            "target_tid": self.target_tid,
            "target_route": self.target_route,
            "direct_connection": self.direct_connection,
            "updated_at": self.updated_at,
        }

    @classmethod
    def from_dict(cls, raw: dict[str, Any]) -> KSwitchBinding:
        return cls(
            panel_tid=str(raw["panel_tid"]).upper(),
            panel_route=int(raw["panel_route"]),
            bound_type=int(raw["bound_type"]),
            target_tid=str(raw["target_tid"]).upper(),
            target_route=int(raw["target_route"]),
            direct_connection=bool(raw.get("direct_connection", False)),
            updated_at=str(raw.get("updated_at", "")),
        )


@dataclass
class WaterHeaterState:
    online: bool | None = None
    power_on: bool | None = None
    target_temp_c: float | None = None
    current_temp_c: float | None = None
    heating: bool | None = None


@dataclass
class MachineryAirState:
    online: bool | None = None
    power_on: bool | None = None
    grade: int = 0


@dataclass
class RemoteControlState:
    family: int
    route: int
    last_ok: bool | None = None
    last_ts: str = ""


@dataclass
class PanelDisplayState:
    """Per-K8pro screen alternating display flags (CMD 0x90 sub=0x1F fam=0x62 op=0xA1)."""

    show_power: bool | None = None
    show_temp: bool | None = None
    show_time: bool | None = None


@dataclass
class PanelGlobalConfig:
    """Global K8pro wall-panel display & lighting rules (ops 0xA3 / 0xA4 / 0xA5)."""

    night_mode: int | None = None
    bg_rgb: tuple[int, int, int] | None = None
    bg_rgb7: tuple[int, int, int] | None = None
    ind_rgb: tuple[int, int, int] | None = None
    ind_rgb7: tuple[int, int, int] | None = None


@dataclass
class PanelKeyBinding:
    """Recorded K8pro/wall-panel physical button binding (family 0x61 sub=0x00)."""

    panel_tid: str
    key_num: int
    gesture: int
    target_type: int
    target_arg1: int = 0
    target_arg2: int = 0
    target_tid: str = ""
    target_channel: int = 0
    label: str = ""
    updated_at: str = ""

    def to_dict(self) -> dict[str, Any]:
        return {
            "panel_tid": self.panel_tid,
            "key_num": self.key_num,
            "gesture": self.gesture,
            "gesture_name": PANEL_GESTURE_MAP.get(self.gesture, f"0x{self.gesture:02X}"),
            "target_type": self.target_type,
            "target_type_name": PANEL_TARGET_TYPE_MAP.get(self.target_type, f"0x{self.target_type:02X}"),
            "target_arg1": self.target_arg1,
            "target_arg2": self.target_arg2,
            "target_tid": self.target_tid,
            "target_channel": self.target_channel,
            "label": self.label,
            "updated_at": self.updated_at,
        }

    @classmethod
    def from_dict(cls, raw: dict[str, Any]) -> PanelKeyBinding:
        return cls(
            panel_tid=str(raw["panel_tid"]).upper(),
            key_num=int(raw["key_num"]),
            gesture=int(raw.get("gesture", PANEL_GESTURE_SINGLE)),
            target_type=int(raw["target_type"]),
            target_arg1=int(raw.get("target_arg1", 0)),
            target_arg2=int(raw.get("target_arg2", 0)),
            target_tid=str(raw.get("target_tid", "")).upper(),
            target_channel=int(raw.get("target_channel", 0)),
            label=str(raw.get("label", "")),
            updated_at=str(raw.get("updated_at", "")),
        )


@dataclass
class RawDeviceState:
    family: int
    route: int
    last_attr: bytes = b""


@dataclass
class P9SStateStore:
    """In-memory snapshot of all live states decoded from P9S frames."""

    coord_id: str | None = None
    host_tid: str | None = None
    mac: str | None = None
    fw_version: str | None = None
    connected: bool = False
    ready: bool = False
    rx_frame_count: int = 0
    rx_cmd90_count: int = 0
    heartbeat_count: int = 0
    gateway_time: dict[str, int] | None = None
    last_time_sync_iso: str | None = None
    time_sync_count: int = 0
    upgrading: bool = False
    gateway_year_order: str | None = None
    clock_sent_year_order: str | None = None
    clock_sent_at: str | None = None
    clock_source: str | None = None
    gateway_report_at: str | None = None
    gateway_offset_seconds: int | None = None
    gateway_report_after_send: bool = False
    gateway_report_prior_send_at: str | None = None
    bound_terminals: dict[str, dict[str, Any]] = field(default_factory=dict)
    discovered_terminals: dict[str, DiscoveredTerminal] = field(default_factory=dict)
    switches: dict[tuple[str, int], bool] = field(default_factory=dict)
    offline_relays: set[tuple[str, int]] = field(default_factory=set)
    dimmers: dict[tuple[str, int], DimmerState] = field(default_factory=dict)
    dimmer_groups: dict[tuple[str, int], DimmerGroupState] = field(default_factory=dict)
    driver_types: dict[tuple[str, int], int] = field(default_factory=dict)
    rgbws: dict[tuple[str, int], RGBWState] = field(default_factory=dict)
    meters_by_route: dict[tuple[str, int], PowerMeterState] = field(default_factory=dict)
    env_sensors: dict[str, EnvSensorState] = field(default_factory=dict)
    panel_displays: dict[str, PanelDisplayState] = field(default_factory=dict)
    panel_global: PanelGlobalConfig = field(default_factory=PanelGlobalConfig)
    panel_key_bindings: dict[tuple[str, int, int], PanelKeyBinding] = field(default_factory=dict)
    panel_key_leds: dict[tuple[str, int], bool] = field(default_factory=dict)
    panel_learning_active: bool = False
    panel_learning_target: dict[str, Any] | None = None
    last_panel_button_event: dict[str, Any] | None = None
    ac_zones: dict[tuple[str, int], ClimateZoneState] = field(default_factory=dict)
    # Keep passive controller reports separate from zone state and command ACKs.
    px_profiles: dict[str, dict[str, Any]] = field(default_factory=dict)
    px_revision: int = 0
    px_operating_modes: dict[str, dict[str, Any]] = field(default_factory=dict)
    ac_da_reports: dict[str, dict[str, Any]] = field(default_factory=dict)
    ac_session_routes: dict[str, set[int]] = field(default_factory=dict)
    known_ac_routes: set[tuple[str, int]] = field(default_factory=set)
    floor_zones: dict[tuple[str, int], ClimateZoneState] = field(default_factory=dict)
    fresh_airs: dict[tuple[str, int], FreshAirState] = field(default_factory=dict)
    music_zones: dict[tuple[str, int], MusicZoneState] = field(default_factory=dict)
    curtains: dict[tuple[str, int], CurtainState] = field(default_factory=dict)
    security_zones: dict[tuple[str, int], SecurityZoneState] = field(default_factory=dict)
    legacy_locks: dict[tuple[str, int], LegacyLockState] = field(default_factory=dict)
    f1_locks: dict[tuple[str, int], F1LockState] = field(default_factory=dict)
    kswitch_bindings: dict[tuple[str, int, int], KSwitchBinding] = field(default_factory=dict)
    water_heaters: dict[tuple[str, int], WaterHeaterState] = field(default_factory=dict)
    machinery_airs: dict[tuple[str, int], MachineryAirState] = field(default_factory=dict)
    remote_controls: dict[tuple[str, int, int], RemoteControlState] = field(default_factory=dict)
    system_settings: dict[tuple[str, int], dict[int, int]] = field(default_factory=dict)
    resource_settings: dict[tuple[str, int, int], dict[str, int | float]] = field(default_factory=dict)
    work_running: dict[tuple[str, int], bool] = field(default_factory=dict)
    work_minutes: dict[tuple[str, int], int] = field(default_factory=dict)
    raw_devices: dict[tuple[str, int, int], RawDeviceState] = field(default_factory=dict)
    # Bounded diagnostic telemetry caches (used by HA Download Diagnostics)
    cmd07_samples: dict[tuple[str, int], dict[str, Any]] = field(default_factory=dict)
    cmd90_samples: dict[tuple[str, int, int, int], dict[str, Any]] = field(default_factory=dict)
    recent_frames: list[dict[str, Any]] = field(default_factory=list)

    @property
    def power_meters(self) -> dict[str, PowerMeterState]:
        """Compatibility view for readers of the original single-route API."""
        return {tid: meter for (tid, route), meter in self.meters_by_route.items() if route == 1}

    def _record_recent_frame(self, entry: dict[str, Any]) -> None:
        self.recent_frames.append(entry)
        if len(self.recent_frames) > 80:
            del self.recent_frames[: len(self.recent_frames) - 80]

    def _ensure_discovered(self, tid: str) -> DiscoveredTerminal:
        tid_up = tid.upper()
        term = self.discovered_terminals.get(tid_up)
        if term is None:
            term = DiscoveredTerminal(tid=tid_up)
            self.discovered_terminals[tid_up] = term
        return term

    def resolve_global_ch(self, target_tid: str, channel: int = 1) -> int | None:
        """Resolve a discovered terminal TID + local channel to P9S 1-byte global_ch."""
        term = self.discovered_terminals.get(target_tid.upper())
        if term is None:
            return None
        return terminal_to_global_ch(term.hw_type, term.physical_num, channel)

    def resolve_target_from_global_ch(self, global_ch: int) -> tuple[str, int] | None:
        """Reverse-resolve a P9S 1-byte global_ch back to (tid, local_channel) among discovered terminals."""
        gch = int(global_ch)
        for tid, term in self.discovered_terminals.items():
            if term.hw_type is None or term.physical_num is None:
                continue
            max_ch = 8 if term.hw_type in (HW_TYPE_P8C, HW_TYPE_RELAY_8CH_A, HW_TYPE_DIMMER_8CH) else 4
            for ch in range(1, max_ch + 1):
                if terminal_to_global_ch(term.hw_type, term.physical_num, ch) == gch:
                    return (tid, ch)
        return None

    def export_panel_bindings(self) -> dict[str, Any]:
        """Serialize persisted K8pro key & climate bindings for HA storage."""
        return {
            "key_bindings": [b.to_dict() for b in self.panel_key_bindings.values()],
            "kswitch_bindings": [b.to_dict() for b in self.kswitch_bindings.values()],
        }

    def load_panel_bindings(self, data: dict[str, Any] | None) -> None:
        """Restore persisted K8pro key & climate bindings from HA storage."""
        if not isinstance(data, dict):
            return
        for item in data.get("key_bindings", ()):
            if not isinstance(item, dict):
                continue
            try:
                b = PanelKeyBinding.from_dict(item)
                self.panel_key_bindings[(b.panel_tid, b.key_num, b.gesture)] = b
            except (KeyError, TypeError, ValueError):
                continue
        # Older K8pro entries always addressed panel route 1 and never relayed
        # through HA. Do not enable a second controller during migration.
        for item in data.get("climate_bindings", ()):
            if not isinstance(item, dict) or not item.get("bound", True):
                continue
            try:
                binding = KSwitchBinding(
                    item["panel_tid"], 1, int(item["climate_type"]) - 1,
                    item["target_tid"], int(item.get("route", 1)), True,
                    str(item.get("updated_at", "")),
                )
                self.kswitch_bindings[binding.key] = binding
            except (KeyError, TypeError, ValueError, AttributeError):
                continue
        for item in data.get("kswitch_bindings", ()):
            if not isinstance(item, dict):
                continue
            try:
                binding = KSwitchBinding.from_dict(item)
                prior = self.kswitch_bindings.get(binding.key)
                if prior is None or binding.updated_at > prior.updated_at or (
                    binding.updated_at == prior.updated_at
                    and (binding.target_tid, binding.target_route) == (prior.target_tid, prior.target_route)
                ):
                    self.kswitch_bindings[binding.key] = binding
            except (KeyError, TypeError, ValueError):
                continue

    def record_gateway_clock(self, received_at: datetime) -> None:
        """Compare a gateway sample to HA wall time, never to the panel display."""
        self.gateway_report_at = received_at.isoformat(timespec="seconds")
        self.gateway_report_after_send = self.clock_sent_at is not None
        self.gateway_report_prior_send_at = self.clock_sent_at
        self.gateway_offset_seconds = None
        if not self.gateway_time:
            return
        try:
            sample = datetime(**{k: v for k, v in self.gateway_time.items() if k != "weekday"})
        except ValueError:
            return  # Uninitialized gateways can send a zero date.
        if 1970 <= sample.year <= 2099:
            local = received_at.replace(tzinfo=None, microsecond=0)
            self.gateway_offset_seconds = int((sample - local).total_seconds())

    @property
    def gateway_clock_needs_sync(self) -> bool:
        """EdgeServer reads the year as big-endian; invalid dates compare unequal."""
        return self.gateway_time is not None and (
            self.gateway_year_order != "big" or self.gateway_offset_seconds != 0
        )

    def clock_diagnostics(self) -> dict[str, Any]:
        return {
            "gateway_year_order": self.gateway_year_order,
            "clock_sent_year_order": self.clock_sent_year_order,
            "clock_sent_at": self.clock_sent_at,
            "clock_source": self.clock_source,
            "gateway_report_at": self.gateway_report_at,
            "gateway_offset_seconds": self.gateway_offset_seconds,
            "gateway_report_after_send": self.gateway_report_after_send,
            "gateway_report_prior_send_at": self.gateway_report_prior_send_at,
            "panel_clock_status": "no_readback",
        }

    def apply_frame(self, frame: Frame5A) -> list[dict[str, Any]]:
        """Update store from a Frame5A and return structured change events."""
        self.rx_frame_count += 1
        d = frame.data
        events: list[dict[str, Any]] = []

        if frame.cmd == 0x03 and len(d) >= 10:
            self.coord_id = d[:8].hex().upper()
            events.append({"type": "auth", "coord_id": self.coord_id})
            return events

        if frame.cmd == 0x04 and len(d) >= 8:
            self.heartbeat_count += 1
            if not self.coord_id:
                self.coord_id = d[:8].hex().upper()
            events.append({"type": "heartbeat"})
            return events

        if frame.cmd == 0x09 and len(d) >= 18:
            cid = d[:8].hex().upper()
            tid = d[10:18].hex().upper()
            if not self.coord_id:
                self.coord_id = cid
            is_new = tid not in self.discovered_terminals
            self._ensure_discovered(tid)
            events.append({"type": "discovered", "tid": tid, "coord_id": cid, "is_new": is_new})
            return events

        if frame.cmd == 0x07 and len(d) >= 11:
            tid = d[:8].hex().upper()
            subtype = d[9]
            plen = d[10]
            payload = d[11 : 11 + plen]
            now_iso = datetime.now().isoformat(timespec="seconds")
            if len(self.cmd07_samples) < 256 or (tid, subtype) in self.cmd07_samples:
                self.cmd07_samples[(tid, subtype)] = {
                    "payload_hex": payload.hex().upper(),
                    "last_ts": now_iso,
                }
            self._record_recent_frame(
                {
                    "ts": now_iso,
                    "cmd": "0x07",
                    "tid": tid,
                    "sub": subtype,
                    "payload_hex": payload.hex().upper(),
                }
            )
            if subtype == 1 and len(payload) == 6:
                self.mac = ":".join(f"{b:02X}" for b in payload)
                events.append({"type": "gateway_mac", "mac": self.mac})
            elif subtype == 2 and len(payload) >= 5:
                self.fw_version = f"{payload[2]}.{payload[3]}.{payload[4]}"
                events.append({"type": "gateway_fw", "fw_version": self.fw_version})
            elif (
                subtype == 3 and d[8] == 0 and plen == 8 and len(d) == 19
                and (self.coord_id is None or self.coord_id == tid)
            ):
                self.gateway_year_order = clock_year_order(payload) or self.gateway_year_order
                dt_info = decode_p9s_datetime(payload)
                self.gateway_time = dt_info
                events.append({"type": "time_request", "tid": tid, "time": dt_info})
            elif (
                subtype == 4 and d[8] == 0 and plen == 1 and len(d) == 12
                and (tid == self.coord_id or tid in self.discovered_terminals)
            ):
                # AttributeUploadCommand: transfer request / block ACK, then success or failure.
                status = payload[0]
                if status in (0x43, 0x06):
                    self.upgrading = True
                elif status in (0x53, 0x46) or status >= 0xF0:
                    self.upgrading = False
            elif subtype == 5 and len(payload) >= 5:
                hw_type = (payload[0] << 8) | payload[1]
                version = f"{payload[2]}.{payload[3]}.{payload[4]}"
                phy = payload[5] if len(payload) >= 6 else 0
                info = {
                    "hw_type": f"0x{hw_type:04X}",
                    "hw_type_int": hw_type,
                    "version": version,
                    "physical_num": phy,
                }
                self.bound_terminals[tid] = info
                term = self._ensure_discovered(tid)
                term.hw_type = hw_type
                term.fw_version = version
                term.physical_num = phy
                if hw_type == HW_TYPE_P9S:
                    self.host_tid = tid
                events.append({"type": "terminal_info", "tid": tid, **info})
            return events

        if frame.cmd != 0x90 or len(d) < 16:
            return events

        self.rx_cmd90_count += 1
        tid = d[:8].hex().upper()
        sub_cmd = d[11]
        family = d[12]
        body = d[13:]
        now_iso = datetime.now().isoformat(timespec="seconds")
        route_key = (
            body[2]
            if len(body) >= 3 and body[:2] == b"\x00\x00"
            else ((body[1] << 8) | (body[2] if len(body) >= 3 else 0) if len(body) >= 2 else 0)
        )
        sample_key = (tid, sub_cmd, family, route_key)
        if sample_key in self.cmd90_samples:
            sample = self.cmd90_samples[sample_key]
            sample["body_hex"] = body.hex().upper()
            sample["count"] = int(sample.get("count", 0)) + 1
            sample["last_ts"] = now_iso
        elif len(self.cmd90_samples) < 256:
            self.cmd90_samples[sample_key] = {
                "body_hex": body.hex().upper(),
                "count": 1,
                "last_ts": now_iso,
            }
        self._record_recent_frame(
            {
                "ts": now_iso,
                "cmd": "0x90",
                "tid": tid,
                "sub": f"0x{sub_cmd:02X}",
                "fam": f"0x{family:02X}",
                "body_hex": body.hex().upper(),
            }
        )

        # This ACK originates from the coordinator, not a discoverable terminal.
        if sub_cmd == 0x1F and family == FAM_SCENE_PROG:
            if len(body) == 8 and body[:2] == b"\x00\x00" and body[3] == 0x10:
                events.append({
                    "type": "local_pattern_ack", "tid": tid, "route": body[2],
                    "total": body[4], "index": body[5], "ok": body[7] == 1,
                })
            return events

        term = self._ensure_discovered(tid)
        term.families_seen.add(family)

        # 0. K8pro / wall-panel button binding ACK & LED ACK: sub_cmd=0x1F, family=0x61
        # Must run BEFORE the body[:2] == 00 00 guard because body[1] carries sub (0=key, 1/2=RF, 3=LED)!
        if sub_cmd == 0x1F and family == FAM_PANEL_BIND and len(body) >= 3 and body[0] == 0x00:
            sub = body[1]
            if sub == PANEL_BIND_SUB_KEY and len(body) >= 8:
                op = body[2]
                target_type = body[3]
                arg1 = body[4]
                arg2 = body[5]
                key_num = body[6]
                gesture = body[7]
                now_iso = datetime.now().isoformat(timespec="seconds")
                if op == PANEL_BIND_OP_BIND and 1 <= key_num <= 10:
                    prev_learn = self.panel_learning_target if self.panel_learning_active else None
                    self.panel_learning_active = False
                    self.panel_learning_target = None
                    existing = self.panel_key_bindings.get((tid, key_num, gesture))
                    target_tid = ""
                    target_ch = 0
                    label = existing.label if existing else ""
                    if prev_learn:
                        target_tid = str(prev_learn.get("target_tid", "")).upper()
                        target_ch = int(prev_learn.get("target_channel", 0))
                        label = str(prev_learn.get("label", label))
                    elif existing and existing.target_type == target_type and existing.target_arg1 == arg1:
                        target_tid = existing.target_tid
                        target_ch = existing.target_channel
                    if target_type == PANEL_TARGET_SWITCH and not target_tid:
                        resolved = self.resolve_target_from_global_ch(arg1)
                        if resolved is not None:
                            target_tid, target_ch = resolved
                    self.panel_key_bindings[(tid, key_num, gesture)] = PanelKeyBinding(
                        panel_tid=tid,
                        key_num=key_num,
                        gesture=gesture,
                        target_type=target_type,
                        target_arg1=arg1,
                        target_arg2=arg2,
                        target_tid=target_tid,
                        target_channel=target_ch,
                        label=label,
                        updated_at=now_iso,
                    )
                    events.append(
                        {
                            "type": "panel_key_bind",
                            "tid": tid,
                            "route": key_num,
                            "op": op,
                            "key_num": key_num,
                            "gesture": gesture,
                            "target_type": target_type,
                            "target_arg1": arg1,
                            "target_arg2": arg2,
                            "val": (target_type << 16) | (arg1 << 8) | gesture,
                            "learned": prev_learn is not None,
                        }
                    )
                elif op == PANEL_BIND_OP_UNBIND and 1 <= key_num <= 10:
                    self.panel_key_bindings.pop((tid, key_num, gesture), None)
                    events.append(
                        {
                            "type": "panel_key_bind",
                            "tid": tid,
                            "route": key_num,
                            "op": op,
                            "key_num": key_num,
                            "gesture": gesture,
                            "val": gesture,
                        }
                    )
                elif op == PANEL_BIND_OP_CANCEL_LEARN:
                    self.panel_learning_active = False
                    self.panel_learning_target = None
                    events.append(
                        {
                            "type": "panel_key_learn",
                            "tid": tid,
                            "route": 0,
                            "op": op,
                            "active": False,
                            "val": 0,
                        }
                    )
                elif op == PANEL_BIND_OP_PRESS5 and 1 <= key_num <= 10:
                    ev_info = {
                        "tid": tid,
                        "key_num": key_num,
                        "gesture": gesture,
                        "gesture_name": PANEL_GESTURE_MAP.get(gesture, f"0x{gesture:02X}"),
                        "timestamp": now_iso,
                    }
                    self.last_panel_button_event = ev_info
                    events.append({"type": "panel_button_press", **ev_info})
                return events
            if sub == PANEL_BIND_SUB_LED and len(body) >= 11:
                key_num = body[2]
                on = body[10] != 0
                if 1 <= key_num <= 10:
                    self.panel_key_leds[(tid, key_num)] = on
                    events.append(
                        {
                            "type": "panel_key_led",
                            "tid": tid,
                            "route": key_num,
                            "op": PANEL_BIND_SUB_LED,
                            "key_num": key_num,
                            "on": on,
                            "val": 1 if on else 0,
                        }
                    )
                return events
            # Ignore other sub=1/2/global-cfg 0x1F 0x61 echoes without polluting raw_devices
            return events

        if len(body) < 3:
            return events

        # bytes 13..14 of the CMD 0x90 report are Application Retain; route is byte 15.
        retain = (body[0] << 8) | body[1]
        route = body[2]
        attr = body[3:]

        # DA/DB describe the terminal. D1/D2/D4/D5 address individual resources.
        if sub_cmd == 0x1F and family == FAM_SYSTEM_BASE and 1 <= route <= 64 and len(attr) >= 5:
            op = attr[0]
            if route == 1 and op == 0xDA:
                profile = decode_px_profile(attr[:5])
                profile["last_ts"] = now_iso
                if self.px_profiles.get(tid, {}).get("product_class") != profile.get("product_class"):
                    self.px_revision += 1
                self.px_profiles[tid] = profile
                if attr[1] == FAM_AC:
                    self.ac_da_reports[tid] = profile
                return events
            if route == 1 and op == 0xDB and attr[:4] == b"\xDB\x00\x00\x00":
                self.px_operating_modes[tid] = {"operate_type": attr[4], "last_ts": now_iso}
                return events
            if op in (0xD1, 0xD2, 0xD3, 0xD4, 0xD5):
                value = ((attr[3] << 8) | attr[4]) if op in (0xD2, 0xD5) else attr[4]
                # D3 is a terminal attribute. Keep the wire route for ACK matching.
                self.system_settings.setdefault((tid, 1 if op == 0xD3 else route), {})[op] = value
                if op == 0xD1 and (tid, route) in self.f1_locks:
                    self.f1_locks[(tid, route)].locked = value == 0
                events.append(
                    {
                        "type": "system_base",
                        "tid": tid,
                        "route": route,
                        "op": op,
                        "val": value,
                    }
                )
                return events

        # SystemBaseFbk normal 0x91 report: type 2 carries continuous work
        # minutes (B:) and a "still running" flag. Application never treats D1
        # in this path as a door-lock state.
        if sub_cmd in _STATE_SUBCMDS and family == FAM_SYSTEM_BASE and attr[:1] == b"\x02":
            if len(attr) != 4:
                return events
            if route and attr[3] in (0, 1):
                work_minutes = (attr[1] << 8) | attr[2]
                key = (tid, route)
                running = attr[3] == 1
                # Keep the episode across TCP reconnects; a stop/reset re-arms it.
                was_active = self.work_running.get(key) and self.work_minutes.get(key, 0) > 0
                self.work_minutes[key] = work_minutes
                self.work_running[key] = running
                events.append(
                    {
                        "type": "work_time",
                        "tid": tid,
                        "route": route,
                        "val": work_minutes,
                        "still_running": running,
                        "remind": running and work_minutes > 0 and not was_active,
                    }
                )
                return events

        # ReportAnalyzer splits 1F by family. Keep configuration echoes separate
        # from actuator state: an A0 echo does not prove successful pairing.
        if sub_cmd == 0x1F and retain == 0 and route and len(attr) == 5:
            if family in (FAM_LEGACY_LOCK, FAM_SECURITY) and attr[:4] == b"\x00\x00\x00\xA0":
                if attr[4] in (0, 1):
                    self.resource_settings.setdefault((tid, family, route), {})["code_action"] = attr[4]
                    events.append({
                        "type": "lock_code" if family == FAM_LEGACY_LOCK else "sensor_code",
                        "tid": tid, "route": route, "op": 0xA0, "val": attr[4],
                    })
                    return events
            name = None
            value = int.from_bytes(attr[3:5], "big")
            if family == FAM_ENV_SENSOR:
                name = {0x30: "association_raw", 0x31: "threshold_1_raw",
                        0x32: "threshold_2_raw", 0x33: "calibration"}.get(attr[0])
                if attr[0] == 0x33:
                    value = _signed16(value) / 100
            elif family == FAM_CURTAIN:
                name = {0x90: "motor_type", 0xA0: "address", 0xB0: "direction",
                        0xC0: "manual_pull", 0xD0: "travel", 0xE0: "angle_factor"}.get(attr[3])
                value = attr[4]
            elif family == FAM_FLOOR_HEAT and attr[1] == 0xA0:
                name = "floor_a0_raw"
            if name:
                self.resource_settings.setdefault((tid, family, route), {})[name] = value
                events.append({"type": "resource_setting", "tid": tid, "family": family,
                               "route": route, "setting": name, "val": value})
                return events

        # 0b. AO water heater: family 0x13 (AOWaterHeaterFbk)
        if sub_cmd in (0x81, 0x21) and family == FAM_THERMOSTAT and route and len(attr) == 4:
            op, val = attr[2], attr[3]
            if op in (0x01, 0x02, 0x03, 0x04, 0x20):
                is_new = (tid, route) not in self.water_heaters
                wh = self.water_heaters.setdefault((tid, route), WaterHeaterState())
                if route not in term.water_heater_routes:
                    term.water_heater_routes.append(route)
                wh.online = True
                if op == 0x01:
                    wh.power_on = val != 0
                    if not wh.power_on:
                        wh.heating = False
                elif op == 0x02:
                    wh.target_temp_c = float(val)
                elif op == 0x03:
                    wh.current_temp_c = float(val)
                elif op == 0x20:
                    wh.heating = val != 0
                events.append(
                    {"type": "water_heater", "tid": tid, "route": route, "op": op, "val": val, "is_new": is_new}
                )
                return events

        # 0c. Machinery air: family 0x14 (MachineryAirFbk)
        if sub_cmd in (0x81, 0x21) and family == FAM_MACHINERY_AIR and route and len(attr) == 4:
            is_on = any(attr[:4])
            grade = attr[3] if is_on else 0
            is_new = (tid, route) not in self.machinery_airs
            ma = self.machinery_airs.setdefault((tid, route), MachineryAirState())
            if route not in term.machinery_air_routes:
                term.machinery_air_routes.append(route)
            ma.online = True
            ma.power_on = is_on
            ma.grade = grade
            events.append(
                {
                    "type": "machinery_air",
                    "tid": tid,
                    "route": route,
                    "op": 0x00,
                    "val": grade,
                    "on": is_on,
                    "is_new": is_new,
                }
            )
            return events

        # 1. Switch / relay status: family 0x11
        if sub_cmd in _STATE_SUBCMDS and family == FAM_SWITCH:
            if retain or not 1 <= route <= 64 or len(attr) != 4 or attr[:2] != b"\x00\x00":
                return events
            # RelayCommand distinguishes 01/00 (offline) from relay values.
            if attr[2] == 0x01:
                if attr[3] not in (0, 1):
                    return events
                if attr[3]:
                    self.offline_relays.discard((tid, route))
                else:
                    self.offline_relays.add((tid, route))
                events.append({"type": "relay_online", "tid": tid, "channel": route, "online": bool(attr[3])})
                return events
            # Accept relay reports and local F0 echoes before restoring or confirming power.
            if attr[2] not in (0x00, 0xF0) or attr[3] not in (0x00, 0xFF):
                return events
            self.offline_relays.discard((tid, route))
            is_on = attr[3] == 0xFF
            self.switches[(tid, route)] = is_on
            # A confirmed P9C OFF ends the episode even without a 0x91 stop.
            if not is_on and term.hw_type in BREAKER_HW_TYPES and (tid, route) in self.work_running:
                self.work_running[(tid, route)] = False
            if route not in term.switch_channels:
                term.switch_channels.append(route)
            if route == 1 and is_on:
                term.initial_on = True
            events.append(
                {
                    "type": "switch",
                    "tid": tid,
                    "channel": route,
                    "on": is_on,
                    "source": "immediate_ack" if sub_cmd == 0x11 else "rs485_poll",
                }
            )
            return events

        # 2. Dimmer / CCT / DALI light: family 0x12
        if sub_cmd in _STATE_SUBCMDS and family == FAM_DIMMER and len(attr) >= 4:
            op = attr[2]

            # 0xAB group brightness, 0xAC group CCT, 0xAD driver metadata.
            # These must never create or mutate a single-channel DimmerState.
            if op in (DIM_OP_GROUP_BRIGHTNESS, DIM_OP_GROUP_CCT):
                expected_length = 4 if op == DIM_OP_GROUP_BRIGHTNESS else 5
                if not 1 <= route <= 64 or len(attr) != expected_length:
                    return events
                val = int.from_bytes(attr[3:], "big")
                events.append(
                    {
                        "type": "dimmer_group",
                        "tid": tid,
                        "route": route,
                        "op": op,
                        "val": val,
                    }
                )
                # A local 0x11 echo can acknowledge a write, but cannot establish state.
                if sub_cmd not in (0x81, 0x21):
                    return events
                if op == DIM_OP_GROUP_CCT:
                    # Keep the last valid report so a bad sample cannot revoke HA color support.
                    if DIM_GROUP_MIN_KELVIN <= val <= DIM_GROUP_MAX_KELVIN:
                        self.dimmer_groups.setdefault((tid, route), DimmerGroupState()).cct_kelvin = val
                elif val <= 100 or val == 0xFF:
                    grp = self.dimmer_groups.setdefault((tid, route), DimmerGroupState())
                    if val != 0:  # Ambiguous AB 00 alone cannot discover a group.
                        grp.confirmed = True
                    grp.on = val not in (0, 0xFF)
                    grp.brightness = val if grp.on else 0
                    if grp.on:
                        grp.last_nonzero_pct = val
                return events

            if op == DIM_OP_DRIVER_TYPE:
                val = attr[3]
                self.driver_types[(tid, route)] = val
                events.append(
                    {
                        "type": "dimmer_metadata",
                        "tid": tid,
                        "route": route,
                        "op": op,
                        "val": val,
                    }
                )
                return events

            # Only create a real dimmer entity for a known single-channel op.
            if op not in (DIM_OP_BRIGHTNESS, 0x01, 0x20, DIM_OP_CCT, DIM_OP_MODE, 0x10):
                return events

            is_new = (tid, route) not in self.dimmers
            dm = self.dimmers.setdefault((tid, route), DimmerState())
            if route not in term.dimmer_channels:
                term.dimmer_channels.append(route)
            val = attr[3]
            event_val = val
            if op == 0x01:
                dm.online = val != 0
            elif op == 0x20:
                dm.overload = val != 0
            elif op == DIM_OP_BRIGHTNESS:
                # Application AdjustRelayFbk: 00000000 and 000000FF are OFF.
                if val in (0x00, 0xFF):
                    dm.on = False
                    dm.brightness = 0
                    event_val = 0
                else:
                    pct = min(100, val)
                    dm.brightness = pct
                    dm.on = pct > 0
                    if pct > 0:
                        dm.last_nonzero_pct = pct
                    event_val = pct
            elif op == DIM_OP_CCT and len(attr) >= 5:
                val = (attr[3] << 8) | attr[4]
                dm.cct_kelvin = val
                event_val = val
            elif op in (DIM_OP_MODE, 0x10):
                dm.mode = val
            events.append(
                {
                    "type": "dimmer",
                    "tid": tid,
                    "route": route,
                    "op": op,
                    "val": event_val,
                    "is_new": is_new,
                }
            )
            return events

        # 3. Electrical telemetry & thresholds: family 0x39
        if sub_cmd in _STATE_SUBCMDS and family == FAM_METER:
            if not route or not attr:
                return events
            metric = attr[0]
            # ReportAnalyzer uses Retain's third nibble for width. Keep the
            # legacy 4-byte readings and switches, never short energy or alarms.
            width = 9 if (retain & 0xF0) == 0x10 else 5
            legacy = retain == 0 and len(attr) == 4 and (
                metric in _METER_SCALED_OPS or metric in _METER_SWITCH_OPS
            )
            if len(attr) != width and not legacy:
                return events
            state_val = attr[3] if legacy else attr[4]
            if metric in _METER_SWITCH_OPS or metric in (
                METER_OP_COMM_FAULT, METER_OP_OVERLOAD, METER_OP_PROTECTION, METER_OP_STATUS
            ):
                maximum = 2 if metric in (METER_OP_PROTECTION, METER_OP_STATUS) else 1
                if state_val > maximum:
                    return events
            elif metric != METER_OP_ENERGY and metric not in _METER_SCALED_OPS:
                return events
            decoded = None
            if metric in _METER_SCALED_OPS:
                decoded = _meter_scaled(attr)
                if decoded is None:
                    return events
            meter = self.meters_by_route.setdefault((tid, route), PowerMeterState())
            field_name = None
            if metric == METER_OP_POWER and decoded is not None:
                value, index, _ = decoded
                # meta low nibble == 1 marks negative power in PowerDetectionFbk.
                meter.power_w = -value if index == 1 else value
                field_name = "power_w"
            elif metric == METER_OP_ENERGY:
                raw = int.from_bytes(attr[1:], "big")
                meter.energy_raw = raw
                # Application uses the low Retain nibble to select 1/1000 vs 1/100 kWh.
                meter.energy_kwh = round(raw / 1000.0, 3) if (retain & 0x0F) == 1 else round(raw / 100.0, 3)
                field_name = "energy_kwh"
            elif metric in (METER_OP_VOLTAGE, METER_OP_CURRENT) and decoded is not None:
                value, phase, _ = decoded
                if metric == METER_OP_VOLTAGE:
                    if phase == 0:
                        meter.voltage_v = value
                        field_name = "voltage_v"
                    elif 1 <= phase <= 3:
                        setattr(meter, f"voltage_l{phase}_v", value)
                        phases = [v for v in (meter.voltage_l1_v, meter.voltage_l2_v, meter.voltage_l3_v) if v is not None]
                        if phases:
                            meter.voltage_v = round(sum(phases) / len(phases), 2)
                        field_name = f"voltage_l{phase}_v"
                else:
                    if phase == 0:
                        meter.current_a = value
                        field_name = "current_a"
                    elif 1 <= phase <= 3:
                        setattr(meter, f"current_l{phase}_a", value)
                        phases = [v for v in (meter.current_l1_a, meter.current_l2_a, meter.current_l3_a) if v is not None]
                        if phases:
                            meter.current_a = round(sum(phases) / len(phases), 2)
                        field_name = f"current_l{phase}_a"
            elif metric == METER_OP_FREQUENCY and decoded is not None:
                value, _, _ = decoded
                meter.frequency_hz = value
                meter.freq_hz = value
                field_name = "frequency_hz"
            elif metric == METER_OP_REACTIVE and decoded is not None:
                value, index, _ = decoded
                meter.reactive_power_var = -value if index == 1 else value
                field_name = "reactive_power_var"
            elif metric == METER_OP_APPARENT and decoded is not None:
                value, index, _ = decoded
                meter.apparent_power_va = -value if index == 1 else value
                field_name = "apparent_power_va"
            elif metric == METER_OP_POWER_FACTOR and decoded is not None:
                value, index, _ = decoded
                meter.power_factor = -value if index == 1 else value
                field_name = "power_factor"
            elif metric == 0x20 and decoded is not None:
                meter.water_volume_m3 = decoded[0]
                field_name = "water_volume_m3"
            elif metric == METER_OP_ONLINE:
                meter.online = meter.online_flag = bool(state_val)
                field_name = "online"
            elif metric == METER_OP_VALVE:
                meter.valve_open = bool(state_val)
                field_name = "valve_open"
            elif metric == METER_OP_LEAK:
                meter.leak = bool(state_val)
                field_name = "leak"
            elif metric == METER_OP_COMM_FAULT:
                meter.comm_fault = bool(attr[4])
                field_name = "comm_fault"
            elif metric == METER_OP_OVERLOAD:
                meter.overload = bool(attr[4])
                meter.overload_value = int.from_bytes(attr[2:4], "big")
                field_name = "overload"
            elif metric == METER_OP_PROTECTION:
                meter.protection = attr[4]
                meter.protection_value_raw = int.from_bytes(attr[2:4], "big")
                field_name = "protection"
            elif metric == METER_OP_STATUS:
                meter.operating_status = attr[4]
                field_name = "operating_status"
            if field_name:
                # Fresh measurements restore this route; fault/config echoes do not.
                if metric == METER_OP_ENERGY or metric in _METER_SCALED_OPS:
                    meter.online = meter.online_flag = True
                events.append({
                    "type": "power_meter", "tid": tid, "route": route,
                    "metric": field_name, "value": getattr(meter, field_name),
                })
            return events

        if sub_cmd == 0x1F and family == FAM_METER:
            if not route or retain != 0 or len(attr) != 5 or not 0xA0 <= attr[0] <= 0xA4:
                return events
            metric = attr[0]
            meter = self.meters_by_route.setdefault((tid, route), PowerMeterState())
            val16 = (attr[3] << 8) | attr[4]
            if metric == 0xA0:
                meter.load_limit_raw = val16
            elif metric == 0xA1:
                meter.lower_limit_raw = val16
            elif metric == 0xA2:
                meter.upper_limit_raw = val16
            elif metric == 0xA3:
                meter.over_limit_action = val16
            else:  # 0xA4
                meter.meter_ratio = val16
            events.append({"type": "power_meter_cfg", "tid": tid, "route": route, "op": metric, "val": val16})
            return events

        # 4. Multi-metric environmental sensors: family 0x32
        # Firmware decompiled_annotated.c:
        #   - K8pro routes 2..9 (L31034-31113)
        #   - 8-in-1 env monitor (0x001D) routes 0x21..0x27 & mirror 0x41..0x47
        # ThinkHome.Application.dll QuantifySensorFbk: attr[0] sign (01/21 negative),
        # attr[1] integer, attr[2] hundredths, attr[3] optional thousandths.
        if sub_cmd in _STATE_SUBCMDS and family == FAM_ENV_SENSOR and len(attr) >= 4:
            env = self.env_sensors.setdefault(tid, EnvSensorState())
            negative = attr[0] in (0x01, 0x21)
            dec = attr[1] + attr[2] / 100.0 + (attr[3] / 1000.0 if len(attr) > 3 else 0.0)
            if negative:
                dec = -dec
            dec = round(dec, 3)
            dec100 = attr[1] * 100 + attr[2]
            if route in (2, 0x21, 0x41):
                env.temp_c = dec
                events.append({"type": "env_sensor", "tid": tid, "metric": "temp_c", "value": env.temp_c})
            elif route in (3, 0x22, 0x42):
                env.humidity_pct = dec
                events.append({"type": "env_sensor", "tid": tid, "metric": "humidity_pct", "value": env.humidity_pct})
            elif route in (4, 0x23, 0x43):
                env.illuminance_lux = dec100
                events.append({"type": "env_sensor", "tid": tid, "metric": "illuminance_lux", "value": env.illuminance_lux})
            elif route in (5, 0x24, 0x44):
                env.pm25 = dec100
                events.append({"type": "env_sensor", "tid": tid, "metric": "pm25", "value": env.pm25})
            elif route in (6, 0x25, 0x45):
                env.co2 = dec100
                events.append({"type": "env_sensor", "tid": tid, "metric": "co2", "value": env.co2})
            elif route in (7, 0x26, 0x46):
                env.voc = dec100
                events.append({"type": "env_sensor", "tid": tid, "metric": "voc", "value": env.voc})
            elif route == 8:
                env.hcho = int(round(dec))
                events.append({"type": "env_sensor", "tid": tid, "metric": "hcho", "value": env.hcho})
            elif route in (0x27, 0x47):
                env.noise_db = attr[1]
                events.append({"type": "env_sensor", "tid": tid, "metric": "noise_db", "value": env.noise_db})
            elif route == 9:
                env.pm10 = dec100
                events.append({"type": "env_sensor", "tid": tid, "metric": "pm10", "value": env.pm10})
            return events

        # 5. Central AC / VRF: family 0x15
        if sub_cmd in _STATE_SUBCMDS and family == FAM_AC and len(attr) >= 4:
            op, val = attr[2], attr[3]
            known_ops = {
                0x01, AC_OP_POWER, AC_OP_MODE, AC_OP_FAN, AC_OP_TARGET_TEMP,
                AC_OP_REMOTE_TEMP, AC_OP_WIND_DIR, AC_OP_ROOM_TEMP, AC_OP_ROOM_TEMP_AVG,
                0x70, 0x80, AC_OP_PANEL_LOCK, AC_OP_FAULT_STATUS, AC_OP_ERROR,
            }
            if op not in known_ops:
                return events
            valid_report = sub_cmd == 0x81 and valid_ac_report(route, op, val)
            if valid_report:
                self.ac_session_routes.setdefault(tid, set()).add(route)
                self.known_ac_routes.add((tid, route))
            is_new_route = (tid, route) not in self.ac_zones
            zone = self.ac_zones.setdefault((tid, route), ClimateZoneState())
            if route not in term.ac_routes:
                term.ac_routes.append(route)
            was_online = zone.online
            if op != 0x01:
                zone.online = True
            if op == 0x01:
                zone.online = val != 0
            elif op == AC_OP_POWER:
                zone.power_on = val != 0
            elif op == AC_OP_MODE:
                zone.mode = val
            elif op == AC_OP_FAN:
                zone.fan_speed = val
            elif op == AC_OP_TARGET_TEMP:
                zone.target_temp_c = float(val)
            elif op == AC_OP_WIND_DIR:
                zone.wind_dir = val
            elif op == AC_OP_ROOM_TEMP:
                zone.room_temp_c = float(val)
            elif op == AC_OP_PANEL_LOCK:
                zone.panel_lock = val
            elif op == 0x70:
                zone.filter_status = val
            elif op == 0x80:
                zone.compressor_on = val != 0
            elif op == AC_OP_FAULT_STATUS:
                zone.fault_status = val != 0
            elif op == AC_OP_ERROR:
                zone.error_code = f"{attr[1]:02X}{val:02X}"
            events.append({
                "type": "ac_zone", "tid": tid, "route": route, "op": op, "val": val,
                "is_new": is_new_route, "valid_report": valid_report, "was_online": was_online,
            })
            return events

        # 6. Central floor heating: family 0x16 (op=0x04 wire polarity inverted: 0=ON, 1=OFF)
        if sub_cmd in _STATE_SUBCMDS and family == FAM_FLOOR_HEAT and len(attr) >= 4:
            op = attr[1]
            val16 = (attr[2] << 8) | attr[3]
            known_ops = {
                FLOOR_OP_POWER, FLOOR_OP_MODE, FLOOR_OP_TARGET_TEMP, FLOOR_OP_HEATING,
                FLOOR_OP_ROOM_TEMP, FLOOR_OP_ONLINE, FLOOR_OP_PANEL_LOCK,
                FLOOR_OP_ROOM_TEMP_AVG, FLOOR_OP_FAULT_STATUS, FLOOR_OP_FAULT_CODE,
            }
            is_new_route = (tid, route) not in self.floor_zones
            # Keep family/route discovery even if a legacy firmware uses an
            # unrecognised op, but never mutate state for it.
            zone = self.floor_zones.setdefault((tid, route), ClimateZoneState())
            if route not in term.floor_routes:
                term.floor_routes.append(route)
            if op not in known_ops:
                return events
            was_online = zone.online
            if op != FLOOR_OP_ONLINE:
                zone.online = True
            if op == FLOOR_OP_POWER:
                # Application FloorHeatingFbk: 0001 is OFF, every other value is ON.
                zone.power_on = val16 != 1
            elif op == FLOOR_OP_MODE:
                zone.mode = val16
            elif op == FLOOR_OP_TARGET_TEMP:
                zone.target_temp_c = _signed_10(val16)
            elif op == FLOOR_OP_ROOM_TEMP:
                zone.room_temp_c = _signed_10(val16)
            elif op == FLOOR_OP_HEATING:
                zone.valve_on = val16 != 0
            elif op == FLOOR_OP_ONLINE:
                zone.online = val16 != 0
            elif op == FLOOR_OP_PANEL_LOCK:
                zone.panel_lock = val16
            elif op == FLOOR_OP_FAULT_STATUS:
                zone.fault_status = val16 != 0
            elif op == FLOOR_OP_FAULT_CODE:
                zone.error_code = f"0x{val16:04X}"
            events.append(
                {"type": "floor_zone", "tid": tid, "route": route, "op": op, "val": val16, "was_online": was_online, "is_new": is_new_route}
            )
            return events

        # 7. Central fresh air / ERV: family 0x17
        if sub_cmd in _STATE_SUBCMDS and family == FAM_FRESH_AIR and len(attr) >= 4:
            op = attr[1]
            val16 = (attr[2] << 8) | attr[3]
            known_ops = {
                FA_OP_ONLINE, FA_OP_POWER, FA_OP_MODE, FA_OP_SUPPLY_FAN,
                FA_OP_EXHAUST_FAN, FA_OP_BYPASS, FA_OP_HUMIDITY, FA_OP_HUMIDITY_AVG,
                FA_OP_OUTDOOR_HUMIDITY, FA_OP_OUTDOOR_HUMIDITY_AVG, FA_OP_TARGET_HUM,
                FA_OP_PM25, FA_OP_VOC, FA_OP_INDOOR_TEMP, FA_OP_INDOOR_TEMP_AVG,
                FA_OP_OUTDOOR_TEMP, FA_OP_OUTDOOR_TEMP_AVG, FA_OP_FILTER_STATUS,
                FA_OP_FILTER_AUX_1, FA_OP_FILTER_AUX_2, FA_OP_ASSIST_WARM,
                FA_OP_AREFACTION, FA_OP_PANEL_LOCK, FA_OP_FAULT_STATUS, FA_OP_FAULT_CODE,
            }
            if op not in known_ops:
                return events
            is_new = (tid, route) not in self.fresh_airs
            fa = self.fresh_airs.setdefault((tid, route), FreshAirState())
            if route not in term.fresh_air_routes:
                term.fresh_air_routes.append(route)
            was_online = fa.online
            if op != FA_OP_ONLINE:
                fa.online = True
            if op == FA_OP_ONLINE:
                fa.online = val16 != 0
            elif op == FA_OP_POWER:
                fa.power_on = val16 != 0
            elif op == FA_OP_MODE:
                fa.mode = -1 if val16 == 21 else val16
            elif op == FA_OP_SUPPLY_FAN:
                fa.fan_speed = val16
            elif op == FA_OP_EXHAUST_FAN:
                fa.exhaust_fan_speed = val16
            elif op == FA_OP_BYPASS:
                fa.bypass = val16
            elif op == FA_OP_HUMIDITY:
                fa.humidity_pct = round(val16 / 10.0, 1)
            elif op == FA_OP_OUTDOOR_HUMIDITY:
                fa.outdoor_humidity_pct = round(val16 / 10.0, 1)
            elif op == FA_OP_TARGET_HUM:
                fa.target_hum = val16
            elif op == FA_OP_PM25:
                fa.pm25 = val16
            elif op == FA_OP_VOC:
                fa.voc = val16
            elif op == FA_OP_INDOOR_TEMP:
                fa.room_temp_c = _signed_10(val16)
            elif op == FA_OP_OUTDOOR_TEMP:
                fa.outdoor_temp_c = _signed_10(val16)
            elif op == FA_OP_FILTER_STATUS:
                fa.filter_status = val16
            elif op == FA_OP_FILTER_AUX_1:
                fa.filter_aux_1 = val16
            elif op == FA_OP_FILTER_AUX_2:
                fa.filter_aux_2 = val16
            elif op == FA_OP_ASSIST_WARM:
                fa.assist_warm = val16 != 0
                fa.aux_heat = fa.assist_warm
            elif op == FA_OP_AREFACTION:
                fa.arefaction = val16 != 0
            elif op == FA_OP_PANEL_LOCK:
                fa.panel_lock = val16
            elif op == FA_OP_FAULT_STATUS:
                fa.fault_status = val16 != 0
            elif op == FA_OP_FAULT_CODE:
                fa.fault_code = (attr[2] << 8) | attr[3]
            events.append({"type": "fresh_air", "tid": tid, "route": route, "op": op, "val": val16, "was_online": was_online, "is_new": is_new})
            return events

        # 8. Background music: family 0x18 (scalar + variable-length track title L14494)
        if sub_cmd in _STATE_SUBCMDS and family == FAM_MUSIC and len(attr) >= 4:
            if not 1 <= route <= 64:
                return events
            title = decode_music_track_title(attr)
            op = attr[2]
            title_ops = (0x40, MUS_OP_TITLE)
            if op in title_ops and title is None:
                return events
            known_ops = {
                MUS_OP_ONLINE, MUS_OP_POWER, MUS_OP_SOURCE, MUS_OP_VOLUME,
                MUS_OP_REMOTE, MUS_OP_TREBLE, MUS_OP_BASS, MUS_OP_TCON,
                MUS_OP_EFFECT, MUS_OP_MUTE, MUS_OP_PLAY_STATE, MUS_OP_TRACK,
                MUS_OP_PLAY_MODE, MUS_OP_LINKAGE, *title_ops,
            }
            if op not in known_ops:
                return events
            is_new = (tid, route) not in self.music_zones
            mu = self.music_zones.setdefault((tid, route), MusicZoneState())
            if route not in term.music_routes:
                term.music_routes.append(route)
            val = attr[3]
            if title is not None:
                mu.track_title = title
            elif op == MUS_OP_ONLINE:
                mu.online = val != 0
            elif op == MUS_OP_POWER:
                mu.power_on = val != 0
            elif op == MUS_OP_SOURCE:
                mu.source = val
            elif op == MUS_OP_VOLUME:
                # Application stores the raw byte; HA scales to 0..100 at display time.
                mu.volume = val
            elif op == MUS_OP_TREBLE:
                mu.treble = val
            elif op == MUS_OP_BASS:
                mu.bass = val
            elif op == MUS_OP_EFFECT:
                mu.effect = val
            elif op == MUS_OP_MUTE:
                mu.muted = val != 0
            elif op == MUS_OP_PLAY_STATE and val in (0, 1, 2):
                mu.playback_state = val
            elif op == MUS_OP_PLAY_MODE:
                mu.play_mode = val
            elif op == MUS_OP_LINKAGE:
                mu.linkage_state = val
            # 0x31/0x35/0x51 are one-shot controls without persistent state in AudioMusicFbk.
            events.append({"type": "music", "tid": tid, "route": route, "op": op, "val": val, "is_new": is_new})
            return events

        # 9. RGBW color light: family 0x19 (FUN_080258d4 + frame_5a_builder_dispatch L14558)
        if sub_cmd in _STATE_SUBCMDS and family == FAM_RGBW and len(attr) >= 4:
            op = attr[0]
            known_ops = {RGBW_OP_RGB, 0x10, RGBW_OP_TWO_BYTE, RGBW_OP_CCT, RGBW_OP_BRIGHTNESS, RGBW_OP_MODE}
            if op not in known_ops:
                return events
            is_new = (tid, route) not in self.rgbws
            rg = self.rgbws.setdefault((tid, route), RGBWState())
            if route not in term.rgbw_routes:
                term.rgbw_routes.append(route)
            val = attr[3]
            if op in (RGBW_OP_RGB, 0x10):
                rg.r, rg.g, rg.b = attr[1], attr[2], attr[3]
                # Application: V:r:g:b; all-zero RGB is OFF regardless of cached brightness.
                rg.on = any((rg.r, rg.g, rg.b))
            elif op in (RGBW_OP_TWO_BYTE, RGBW_OP_CCT):
                val = (attr[2] << 8) | attr[3]
                rg.cct_kelvin = val
            elif op == RGBW_OP_BRIGHTNESS:
                if val in (0x00, 0xFF):
                    rg.on = False
                    rg.brightness = 0
                    val = 0
                else:
                    rg.brightness = min(100, val)
                    rg.on = rg.brightness > 0
                    if rg.brightness > 0:
                        rg.last_nonzero_pct = rg.brightness
                    val = rg.brightness
            elif op == RGBW_OP_MODE:
                rg.mode = val
                if val != 0:
                    rg.on = True
            events.append({"type": "rgbw", "tid": tid, "route": route, "op": op, "val": val, "is_new": is_new})
            return events

        # 10. Motorized curtains / blinds: family 0x21
        if sub_cmd in _STATE_SUBCMDS and family == FAM_CURTAIN and len(attr) >= 4:
            op, val = attr[2], attr[3]
            known_ops = {
                CURTAIN_OP_LEGACY, CURTAIN_OP_POSITION, CURTAIN_OP_TILT, 0x01,
                CURTAIN_OP_LIGHT, CURTAIN_OP_DRY, CURTAIN_OP_AIR_DRY,
                CURTAIN_OP_DISINFECT, CURTAIN_OP_ANION,
            }
            if op not in known_ops:
                return events
            is_new_route = (tid, route) not in self.curtains
            curtain = self.curtains.setdefault((tid, route), CurtainState())
            if route not in term.curtain_routes:
                term.curtain_routes.append(route)
            if op == CURTAIN_OP_LEGACY:
                curtain.legacy_state = val
                curtain.moving = val in (1, 2) and sub_cmd == 0x11
                if val in (1, 2) and sub_cmd == 0x81:
                    curtain.position = 100 if val == 1 else 0
            elif op == CURTAIN_OP_POSITION:
                curtain.raw_action = val
                if val <= 100:
                    curtain.position = val
                    curtain.moving = False
                elif val == CURTAIN_VAL_STOP:
                    curtain.moving = False
                elif val in (CURTAIN_VAL_OPEN, CURTAIN_VAL_CLOSE):
                    curtain.moving = sub_cmd == 0x11
                    if sub_cmd == 0x81:
                        curtain.position = 100 if val == CURTAIN_VAL_OPEN else 0
            elif op == CURTAIN_OP_TILT:
                curtain.tilt = val
            elif op == 0x01:
                curtain.online = val != 0
            elif op in (CURTAIN_OP_LIGHT, CURTAIN_OP_DRY, CURTAIN_OP_AIR_DRY,
                        CURTAIN_OP_DISINFECT, CURTAIN_OP_ANION):
                curtain.auxiliary[op] = val
            events.append({"type": "curtain", "tid": tid, "route": route, "op": op, "val": val, "is_new": is_new_route})
            return events

        # 10b. Traditional wired electric lock: family 0x22 (Application ElectricLockFbk).
        # Never create a curtain entity for this family.
        if sub_cmd in _STATE_SUBCMDS and family == FAM_LEGACY_LOCK and len(attr) >= 4:
            op, val = attr[2], attr[3]
            if op not in (LOCK_OP_ONLINE, LOCK_OP_POWER, LOCK_OP_EVENT, LOCK_OP_ERROR):
                return events
            is_new = (tid, route) not in self.legacy_locks
            lock = self.legacy_locks.setdefault((tid, route), LegacyLockState())
            if op != LOCK_OP_ONLINE:
                lock.online = True
            if op == LOCK_OP_ONLINE:
                lock.online = val != 0
            elif op == LOCK_OP_POWER:
                # ElectricLockFbk: 00 -> FStateVal 0 (locked), non-zero -> unlocked.
                lock.locked = val == 0
            elif op == LOCK_OP_EVENT:
                lock.event = val
                if val == 0x04:  # vibration alarm
                    lock.alarm = True
                    if sub_cmd == 0x81:
                        events.append({"type": "security_event", "tid": tid, "route": route,
                                       "event": "lock_vibration", "family": family})
            elif op == LOCK_OP_ERROR:
                lock.error_code = val
            events.append({"type": "legacy_lock", "tid": tid, "route": route, "op": op, "val": val, "is_new": is_new})
            return events

        # 11. Security / binary sensor zones: family 0x31
        if sub_cmd in _STATE_SUBCMDS and family == FAM_SECURITY:
            if retain != 0 or not 1 <= route <= 64 or len(attr) != 4 or attr[:2] != b"\x00\x00":
                return events
            op, val = attr[2], attr[3]
            if not _valid_security_value(op, val):
                return events
            is_new = (tid, route) not in self.security_zones
            sec = self.security_zones.setdefault((tid, route), SecurityZoneState())
            if route not in term.security_zones:
                term.security_zones.append(route)
            if op in (SEC_OP_ALARM, SEC_OP_STATE, SEC_OP_DOOR_EVENT):
                sec.update_trigger(op, val)
            elif op == SEC_OP_BATTERY:
                # TriggerSensorFbk: FE = low battery, FF = recovered,
                # other values are the battery percentage.
                if val == 0xFE:
                    sec.battery_low = True
                elif val == 0xFF:
                    sec.battery_low = False
                else:
                    # A percentage alone must not cancel a latched FE notification.
                    if sec.battery_low is None:
                        sec.battery_low = False
                    sec.battery_pct = val
            elif op == SEC_OP_ARM:
                sec.armed = bool(val)
            elif op == SEC_OP_TX_BATTERY_FAULT:
                sec.transmitter_battery_fault = bool(val)
            elif op == SEC_OP_TAMPER:
                # SecurityCommand 50/02 is a transmitter restart, not tamper.
                if val in (0, 1):
                    sec.tamper = bool(val)
            elif op == SEC_OP_RSSI:
                # FF/FE/FD are special Application signal states; keep raw value.
                sec.rssi_raw = val
                sec.rssi = val if val < 0xFD else None
            if sub_cmd == 0x81:
                event = {
                    (SEC_OP_ALARM, 1): "alarm", (SEC_OP_DOOR_EVENT, 2): "open_timeout",
                    (SEC_OP_BATTERY, 0xFE): "battery_low", (SEC_OP_TAMPER, 1): "tamper",
                    (SEC_OP_TAMPER, 2): "transmitter_restart",
                }.get((op, val))
                if event:
                    events.append({"type": "security_event", "tid": tid, "route": route,
                                   "event": event, "family": family})
            events.append({"type": "security", "tid": tid, "route": route, "op": op, "val": val, "is_new": is_new})
            return events

        # 11b. Virtual HA button press from K8pro / panel bound to 0x30: sub_cmd=0x81, family=0x61
        if sub_cmd in _STATE_SUBCMDS and family == FAM_PANEL_BIND and len(attr) >= 4:
            key_num = route
            gesture = attr[3]
            now_iso = datetime.now().isoformat(timespec="seconds")
            ev_info = {
                "tid": tid,
                "key_num": key_num,
                "gesture": gesture,
                "gesture_name": PANEL_GESTURE_MAP.get(gesture, f"0x{gesture:02X}"),
                "timestamp": now_iso,
            }
            self.last_panel_button_event = ev_info
            events.append({"type": "panel_button_press", **ev_info})
            return events

        # 11c. K8pro panel display, climate-binding & lighting echo: sub_cmd=0x1F, family=0x62
        if sub_cmd == 0x1F and family == FAM_PANEL_SYNC and len(attr) >= 5:
            op = attr[0]
            if op == PANEL_OP_CLIMATE_BIND:
                # Only the client knows whether this echo matches a pending
                # write. A delayed or unrelated reply must never retarget HA.
                if (len(attr) >= 12 and attr[1] in (1, 2)
                        and attr[2] in PANEL_CLIMATE_TYPE_MAP):
                    events.append({
                        "type": "panel_climate_bind", "tid": tid, "route": route,
                        "op": op, "climate_type": attr[2], "bound": attr[1] == 1,
                        "target_tid": attr[3:11].hex().upper(), "zone_route": attr[11],
                    })
                return events
            if op == PANEL_OP_SHOW_ITEM and attr[1] in (1, 2):
                enabled = attr[1] == 1
                item = attr[2]
                pd = self.panel_displays.setdefault(tid, PanelDisplayState())
                if item == PANEL_ITEM_POWER:
                    pd.show_power = enabled
                elif item == PANEL_ITEM_TEMP:
                    pd.show_temp = enabled
                elif item == PANEL_ITEM_TIME:
                    pd.show_time = enabled
                else:
                    return events
                events.append(
                    {
                        "type": "panel_display",
                        "tid": tid,
                        "route": item,
                        "op": op,
                        "item": item,
                        "enabled": enabled,
                        "val": 1 if enabled else 0,
                    }
                )
                return events
            if op == PANEL_OP_NIGHT_MODE:
                mode = attr[2]
                if mode in PANEL_NIGHT_MODE_MAP:
                    self.panel_global.night_mode = mode
                    events.append(
                        {
                            "type": "panel_global",
                            "tid": tid,
                            "route": 1,
                            "op": op,
                            "night_mode": mode,
                            "val": mode,
                        }
                    )
                return events
            if op in (PANEL_OP_BG_COLOR, PANEL_OP_IND_COLOR):
                r7, g7, b7 = attr[2], attr[3], attr[4]
                rgb8 = panel_rgb_7to8(r7, g7, b7)
                if op == PANEL_OP_BG_COLOR:
                    self.panel_global.bg_rgb7 = (r7, g7, b7)
                    self.panel_global.bg_rgb = rgb8
                else:
                    self.panel_global.ind_rgb7 = (r7, g7, b7)
                    self.panel_global.ind_rgb = rgb8
                events.append(
                    {
                        "type": "panel_global",
                        "tid": tid,
                        "route": 1,
                        "op": op,
                        "rgb": rgb8,
                        "rgb7": (r7, g7, b7),
                        "val": (r7 << 16) | (g7 << 8) | b7,
                    }
                )
                return events
            return events

        # 11d. KSwitch panel operation / query (family 0x62)
        # Application: CommType 0x81 = KSwitchFbk (panel action), 0x20 = KSwitchSearchFbk
        # (panel state query). ResVal[0] is the panel key code; action value is ResVal[3].
        if family == FAM_PANEL_SYNC and sub_cmd == 0x81 and len(attr) >= 4:
            events.append(
                {
                    "type": "kswitch_action",
                    "tid": tid,
                    "route": route,
                    "op": attr[0],
                    "val": attr[3],
                }
            )
            return events

        if family == FAM_PANEL_SYNC and sub_cmd == 0x20 and len(attr) >= 1:
            if attr[0] == 0x40 and (retain or len(attr) != 4 or not 1 <= route <= 64):
                return events
            events.append(
                {
                    "type": "kswitch_query",
                    "tid": tid,
                    "route": route,
                    "key": attr[0],
                }
            )
            return events

        # 11e. Infrared / wireless execute-learn feedback (family 0x41 / 0x51)
        # Application InfraredFbk / WirelessFbk: ResVal[2] == 1 -> FStateVal=1.
        if sub_cmd in _STATE_SUBCMDS and family in (FAM_KEYPAD_10, FAM_KEYPAD_15) and len(attr) >= 3:
            now_iso = datetime.now().isoformat(timespec="seconds")
            ok = attr[2] == 1
            self.remote_controls[(tid, family, route)] = RemoteControlState(
                family=family,
                route=route,
                last_ok=ok,
                last_ts=now_iso,
            )
            events.append(
                {
                    "type": "remote_feedback",
                    "tid": tid,
                    "family": family,
                    "route": route,
                    "ok": ok,
                    "val": attr[2],
                }
            )
            return events

        # 12. Universal raw fallback for any other family (0x41/0x51/0x62/0x71/future).
        # Keep 0x1F config ACKs observable even when a family has no dedicated model.
        if sub_cmd in _STATE_SUBCMDS or (
            sub_cmd == 0x1F
            and family in (FAM_DIMMER, FAM_CURTAIN, FAM_SECURITY, FAM_ENV_SENSOR, FAM_METER)
        ):
            raw_dev = self.raw_devices.setdefault((tid, family, route), RawDeviceState(family=family, route=route))
            raw_dev.last_attr = bytes(attr)
            events.append(
                {"type": "raw", "tid": tid, "family": family, "route": route, "attr_hex": attr.hex().upper()}
            )
            return events

        return events
