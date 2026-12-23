"""Pure-Python 5A-A5 universal wire protocol codec & live state store for ThinkHome P9S (v0.7.0).

Zero Home Assistant dependencies — can be imported and tested standalone.
Implements the firmware-verified (0x080137E0 / 0x0800F344 / 0x08007378 / 0x08009CB8 /
0x0800ADF4 / 0x0801A22C / 0x08025F50 / 0x080258D4 / 0x08026D48 / 0x08026B38 / 0x0801B054)
and live-verified ThinkHome P9S TCP 3030 & UDP 1011 protocols across all device families.
"""
from __future__ import annotations

from dataclasses import dataclass, field
from datetime import datetime
import socket
from typing import Any

from .px_catalog import PX_CATALOG
from .const import (
    CURTAIN_VAL_CLOSE,
    CURTAIN_VAL_OPEN,
    CURTAIN_VAL_STOP,
    DiscoveredTerminal,
    FAM_AC,
    FAM_CURTAIN,
    FAM_CURTAIN_GRP,
    FAM_DIMMER,
    FAM_ENV_SENSOR,
    FAM_F1F2,
    FAM_FLOOR_HEAT,
    FAM_FRESH_AIR,
    FAM_KEYPAD_10,
    FAM_KEYPAD_15,
    FAM_METER,
    FAM_MUSIC,
    FAM_PANEL_BIND,
    FAM_PANEL_SYNC,
    FAM_RGBW,
    FAM_SECURITY,
    FAM_SWITCH,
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
    PANEL_TARGET_CURTAIN,
    PANEL_TARGET_HA_EVENT,
    PANEL_TARGET_LOCAL_SCENE,
    PANEL_TARGET_SWITCH,
    PANEL_TARGET_TYPE_MAP,
)

H5 = b"\x5a\xa5"
T5 = b"\x5b\xb5"

# Family 0x12 (Dimmer / CCT / DALI) CMD 0x10 ops
DIM_OP_BRIGHTNESS = 0x00
DIM_OP_CCT = 0xA4
DIM_OP_MODE = 0xA8
DIM_OP_AUX_BRI = 0xAD
DIM_OP_AUX_CCT = 0xAC

# Family 0x15 (P9X-KT central AC) CMD 0x10 wire ops (firmware adds +0x10 -> 0x20..0x60)
AC_OP_POWER = 0x10
AC_OP_MODE = 0x20
AC_OP_FAN = 0x30
AC_OP_TARGET_TEMP = 0x40
AC_OP_WIND_DIR = 0x50
AC_OP_ROOM_TEMP = 0x60
AC_OP_PANEL_LOCK = 0x90
AC_OP_ERROR = 0xE0

# Family 0x16 (P9X-DN floor heating) CMD 0x10 wire ops (firmware adds -0x70 -> 0x94..0xA0)
FLOOR_OP_POWER = 0x04  # wire inverted: 0=ON, 1=OFF
FLOOR_OP_MODE = 0x05
FLOOR_OP_TARGET_TEMP = 0x06
FLOOR_OP_AUX = 0x07
FLOOR_OP_ROOM_TEMP = 0x08
FLOOR_OP_VALVE = 0x09
FLOOR_OP_PANEL_LOCK = 0x10

# Family 0x17 (P9X-XF central fresh air / ERV) CMD 0x10 wire ops (DATA[19])
FA_OP_POWER = 0x10
FA_OP_MODE = 0x20
FA_OP_FAN = 0x30
FA_OP_BYPASS = 0x31
FA_OP_AUX_HEAT = 0x32
FA_OP_TARGET_HUM = 0x46
FA_OP_PM25 = 0x50
FA_OP_CO2 = 0x58
FA_OP_ROOM_TEMP = 0x60
FA_OP_TARGET_TEMP = 0x66
FA_OP_HUMIDITY = 0x70
FA_OP_FILTER_RESET = 0x74
FA_OP_PANEL_LOCK = 0x90

# Family 0x18 (P9X-YY background music) CMD 0x10 wire ops (DATA[20])
MUS_OP_POWER = 0x10
MUS_OP_SOURCE = 0x20
MUS_OP_VOLUME = 0x30
MUS_OP_REMOTE = 0x31  # 9159 navigation, 9169 relative volume
MUS_OP_TREBLE = 0x32
MUS_OP_BASS = 0x34
MUS_OP_EFFECT = 0x36
MUS_OP_MUTE = 0x38
MUS_OP_PLAY_STATE = 0x50
MUS_OP_TRACK = 0x51
MUS_OP_PLAY_MODE = 0x53
MUS_OP_TITLE = 0x56

# Family 0x19 (RGBW color light, FUN_080258d4) CMD 0x10 wire ops (DATA[18])
RGBW_OP_RGB = 0x00         # 3B RGB at DATA[19..21]
RGBW_OP_TWO_BYTE = 0x02    # 2B CCT/value at DATA[20..21] (sel=0x10 verified!)
RGBW_OP_BRIGHTNESS = 0x03  # 1B white/brightness at DATA[21]
RGBW_OP_MODE = 0x20        # 1B mode at DATA[21]
RGBW_OP_CCT = 0xA0         # RX compat

# Family 0x21 / 0x22 (P9X-CL motorized curtains / groups) CMD 0x10 wire ops
CURTAIN_OP_POSITION = 0x10
CURTAIN_OP_TILT = 0x20
CURTAIN_OP_QUERY = 0x90    # 7B RS-485 route status probe (FUN_08027214)
CURTAIN_GRP_OP_POS = 0x10
CURTAIN_GRP_OP_MODE = 0x40
CURTAIN_GRP_OP_CALIB = 0xA0

# Family 0x31 (Security / binary sensors)
SEC_OP_STATE = 0x00
SEC_OP_BATTERY = 0x10
SEC_OP_ARM = 0x20
# Firmware verified (cmd10_e1_handler L12565 + FUN_08026d48):
# Security writes MUST use sel=0x0F (24B DATA, op+0x10 -> 0xB2); sel=0x10 is no-op!
SEC_CFG_OP_B2 = 0xA2

_STATE_SUBCMDS = frozenset({0x11, 0x20, 0x21, 0x81})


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
    *,
    year_order: str = "little",
) -> bytes:
    """CMD 0x08 sub 3: Sync wall clock to P9S gateway & broadcast on RS-485 (K8pro clock).

    Firmware verified (frame_5a_parser 0x08013962..0x08013a36 & FUN_08011dec):
      DATA = coord_id[8] + 00 03 08 + year[2] month day weekday hour min sec
      Legacy replay uses LE year, Sunday 7. AttributeAct uses BE year, Sunday 0.
      LEN  = 0x14 (19B DATA, 27B total). Safe in active sessions (unlike sub=2).
    """
    cid = _parse_tid(coord_id_hex)
    now = dt if dt is not None else datetime.now()
    if not (1970 <= now.year <= 2099):
        raise ValueError(f"P9S year must be 1970..2099, got {now.year}")
    weekday = now.isoweekday() % 7 if year_order == "big" else now.isoweekday()
    payload = now.year.to_bytes(2, year_order) + bytes(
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
    if climate_type not in PANEL_CLIMATE_TYPE_MAP:
        raise ValueError(f"unsupported climate_type: {climate_type} (expected 1=AC, 2=Floor, 3=FreshAir)")
    if not (1 <= int(route) <= 64):
        raise ValueError(f"climate route must be 1..64, got {route}")
    target_tid = _parse_tid(target_tid_hex)
    payload = bytes((0x01 if bind else 0x02, climate_type)) + target_tid + bytes((int(route) & 0xFF, 0x00))
    return build_cmd10_panel_cfg(seq, k8_tid_hex, PANEL_OP_CLIMATE_BIND, payload)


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
    """Universal 22-byte DATA CMD 0x10 builder for any P9S family/selector."""
    tid = _parse_tid(tid_hex)
    data = (
        b"\x00"
        + tid
        + b"\x00\x00\x00\x00"
        + bytes((sel & 0xFF, family & 0xFF, 0x00, 0x00, route & 0xFF, d18 & 0xFF, d19 & 0xFF, d20 & 0xFF, d21 & 0xFF))
    )
    return build_5a(seq, 0x10, data)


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
    if op in (DIM_OP_CCT, DIM_OP_AUX_CCT):
        tid = _parse_tid(tid_hex)
        data = (
            b"\x00"
            + tid
            + b"\x00\x00\x00\x00\x10\x12\x00\x00"
            + bytes((channel, 0x00, 0x00, op & 0xFF, (value >> 8) & 0xFF, value & 0xFF))
        )
        return build_5a(seq, 0x10, data)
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
    return build_cmd10_raw(seq, tid_hex, 0x10, FAM_FRESH_AIR, route, 0, op, 0, value)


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
    """CMD 0x10: Smart door lock control via sel=0x0F, family=0x91, d18=0xD1."""
    return build_cmd10_raw(seq, tid_hex, 0x0F, FAM_F1F2, 1, 0xD1, 0, 0, 1 if unlock else 0)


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


def build_cmd10_curtain_group(
    seq: int,
    tid_hex: str,
    route: int,
    op: int,
    value: int,
) -> bytes:
    """CMD 0x10: Curtain/window group variant (family 0x22, FUN_080187d0)."""
    if not (1 <= route <= 64):
        raise ValueError(f"curtain group route must be 1..64, got {route}")
    return build_cmd10_raw(seq, tid_hex, 0x10, FAM_CURTAIN_GRP, route, 0, 0, op, value)


def build_cmd10_security_cfg(
    seq: int,
    tid_hex: str,
    zone: int,
    op: int = SEC_CFG_OP_B2,
    val16: int = 1,
) -> bytes:
    """CMD 0x10: Security config/arm write (family 0x31, sel=0x0F, 24-byte DATA, FUN_08026d48).

    Firmware verified: sel=0x10 is a no-op in cmd10_generic_handler (L12258);
    real writes MUST use sel=0x0F with 24-byte DATA (DATA[21]=op, DATA[22..23]=u16BE).
    """
    if not (1 <= zone <= 64):
        raise ValueError(f"security zone must be 1..64, got {zone}")
    tid = _parse_tid(tid_hex)
    data = (
        b"\x00"
        + tid
        + b"\x00\x00\x00\x00\x0f\x31\x00\x00"
        + bytes((zone, 0x00, 0x00, 0x00, op & 0xFF, (val16 >> 8) & 0xFF, val16 & 0xFF))
    )
    return build_5a(seq, 0x10, data)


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
    """CMD 0x10: Active read-only status query for silent slaves.

    - 0x21 curtain: sel=0x10, op=0x90 (7-byte RS-485 probe)
    - 0x22 curtain group: sel=0x20, d20=op
    - 0x39 meter / 0x62 panel sync: sel=0x20, d18=op
    """
    if not (1 <= route <= 64):
        raise ValueError(f"query route must be 1..64, got {route}")
    if family == FAM_CURTAIN:
        return build_cmd10_curtain(seq, tid_hex, route, 0, op=CURTAIN_OP_QUERY)
    if family == FAM_CURTAIN_GRP:
        return build_cmd10_raw(seq, tid_hex, 0x20, family, route, 0, 0, op, 0)
    if family in (FAM_METER, FAM_PANEL_SYNC):
        return build_cmd10_raw(seq, tid_hex, 0x20, family, route, op, 0, 0, 0)
    raise ValueError(f"active query not supported for family 0x{family:02X}")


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
    voltage_v: float | None = None
    current_a: float | None = None
    power_w: float | None = None
    energy_raw: int | None = None
    power_factor: float | None = None
    temp_c: float | None = None
    freq_hz: float | None = None
    overcurrent_limit_a: int | None = None
    undervoltage_limit_v: int | None = None
    overvoltage_limit_v: int | None = None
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
    valve_on: bool | None = None
    panel_lock: int | None = None


@dataclass
class FreshAirState:
    online: bool | None = None
    power_on: bool | None = None
    mode: int | None = None
    fan_speed: int | None = None
    bypass: int | None = None
    aux_heat: bool | None = None
    target_temp_c: float | None = None
    target_hum: int | None = None
    pm25: int | None = None
    co2: int | None = None
    room_temp_c: float | None = None
    humidity_pct: int | None = None
    panel_lock: int | None = None


@dataclass
class MusicZoneState:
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


@dataclass
class CurtainState:
    online: bool | None = None
    position: int | None = None
    tilt: int | None = None
    moving: bool | None = None
    raw_action: int | None = None


@dataclass
class SecurityZoneState:
    triggered: bool | None = None
    armed: bool | None = None
    battery_pct: int | None = None


@dataclass
class F1LockState:
    locked: bool = True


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
class PanelClimateBinding:
    """Recorded K8pro built-in HVAC screen binding (family 0x62 op=0xA0)."""

    panel_tid: str
    climate_type: int  # 1=AC, 2=Floor, 3=FreshAir
    bound: bool
    target_tid: str
    route: int
    updated_at: str = ""

    def to_dict(self) -> dict[str, Any]:
        return {
            "panel_tid": self.panel_tid,
            "climate_type": self.climate_type,
            "climate_type_name": PANEL_CLIMATE_TYPE_MAP.get(self.climate_type, str(self.climate_type)),
            "bound": self.bound,
            "target_tid": self.target_tid,
            "route": self.route,
            "updated_at": self.updated_at,
        }

    @classmethod
    def from_dict(cls, raw: dict[str, Any]) -> PanelClimateBinding:
        return cls(
            panel_tid=str(raw["panel_tid"]).upper(),
            climate_type=int(raw["climate_type"]),
            bound=bool(raw.get("bound", True)),
            target_tid=str(raw.get("target_tid", "")).upper(),
            route=int(raw.get("route", 1)),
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
    dimmers: dict[tuple[str, int], DimmerState] = field(default_factory=dict)
    rgbws: dict[tuple[str, int], RGBWState] = field(default_factory=dict)
    power_meters: dict[str, PowerMeterState] = field(default_factory=dict)
    env_sensors: dict[str, EnvSensorState] = field(default_factory=dict)
    panel_displays: dict[str, PanelDisplayState] = field(default_factory=dict)
    panel_global: PanelGlobalConfig = field(default_factory=PanelGlobalConfig)
    panel_key_bindings: dict[tuple[str, int, int], PanelKeyBinding] = field(default_factory=dict)
    panel_climate_bindings: dict[tuple[str, int], PanelClimateBinding] = field(default_factory=dict)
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
    f1_locks: dict[tuple[str, int], F1LockState] = field(default_factory=dict)
    raw_devices: dict[tuple[str, int, int], RawDeviceState] = field(default_factory=dict)
    # Bounded diagnostic telemetry caches (used by HA Download Diagnostics)
    cmd07_samples: dict[tuple[str, int], dict[str, Any]] = field(default_factory=dict)
    cmd90_samples: dict[tuple[str, int, int, int], dict[str, Any]] = field(default_factory=dict)
    recent_frames: list[dict[str, Any]] = field(default_factory=list)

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
            "climate_bindings": [b.to_dict() for b in self.panel_climate_bindings.values()],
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
        for item in data.get("climate_bindings", ()):
            if not isinstance(item, dict):
                continue
            try:
                cb = PanelClimateBinding.from_dict(item)
                self.panel_climate_bindings[(cb.panel_tid, cb.climate_type)] = cb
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
        term = self._ensure_discovered(tid)
        term.families_seen.add(family)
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

        if len(body) < 3 or body[:2] != b"\x00\x00":
            return events

        route = body[2]
        attr = body[3:]

        # SystemBaseSetFbk: route 1 here is a terminal-wide setting, not an
        # indoor unit. A DB report is an independent operating-mode sample.
        if sub_cmd == 0x1F and family == FAM_F1F2 and route == 1 and len(attr) == 5:
            if attr[0] == 0xDA:
                profile = decode_px_profile(attr)
                profile["last_ts"] = now_iso
                if self.px_profiles.get(tid, {}).get("product_class") != profile.get("product_class"):
                    self.px_revision += 1
                self.px_profiles[tid] = profile
                if attr[1] == FAM_AC:
                    self.ac_da_reports[tid] = profile
                return events
            if attr[:4] == b"\xDB\x00\x00\x00":
                self.px_operating_modes[tid] = {"operate_type": attr[4], "last_ts": now_iso}
                return events

        # 1. Switch / relay status: family 0x11
        if sub_cmd in _STATE_SUBCMDS and family == FAM_SWITCH and len(attr) >= 4:
            is_on = attr[3] != 0
            self.switches[(tid, route)] = is_on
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
            is_new = (tid, route) not in self.dimmers
            dm = self.dimmers.setdefault((tid, route), DimmerState())
            if route not in term.dimmer_channels:
                term.dimmer_channels.append(route)
            op = attr[2]
            val = attr[3]
            if op == 0x01:
                dm.online = val != 0
            elif op == 0x20:
                dm.overload = val != 0
            elif op in (DIM_OP_BRIGHTNESS, DIM_OP_AUX_BRI):
                # AdjustRelayAct.Close uses FF for brightness. Older reports
                # may also carry zero. Normalize both for the UI and ACKs.
                if op == DIM_OP_BRIGHTNESS and val == 0xFF:
                    val = 0
                if val == 0xFF:
                    dm.on = True
                    dm.brightness = dm.brightness or 100
                else:
                    dm.brightness = min(100, val)
                    dm.on = val > 0
                    if 1 <= val <= 100:
                        dm.last_nonzero_pct = val
            elif op in (DIM_OP_CCT, DIM_OP_AUX_CCT) and len(attr) >= 5:
                val = (attr[3] << 8) | attr[4]
                dm.cct_kelvin = val
            elif op in (DIM_OP_MODE, 0x10):
                dm.mode = val
            else:
                return events
            events.append({"type": "dimmer", "tid": tid, "route": route, "op": op, "val": val, "is_new": is_new})
            return events

        # 3. Electrical telemetry & thresholds: family 0x39 + 0x1F 0x91 D2
        if sub_cmd in _STATE_SUBCMDS and family == FAM_METER and len(attr) >= 5:
            meter = self.power_meters.setdefault(tid, PowerMeterState())
            metric = attr[0]
            val16 = (attr[3] << 8) | attr[4]
            if metric == 0x03:
                meter.voltage_v = round(val16 / 100.0, 2)
                events.append({"type": "power_meter", "tid": tid, "metric": "voltage_v", "value": meter.voltage_v})
            elif metric == 0x04:
                meter.current_a = round(val16 / 100.0, 2)
                events.append({"type": "power_meter", "tid": tid, "metric": "current_a", "value": meter.current_a})
            elif metric == 0x01:
                meter.power_w = round(val16 / 100.0, 2)
                events.append({"type": "power_meter", "tid": tid, "metric": "power_w", "value": meter.power_w})
            elif metric == 0x02:
                meter.energy_raw = (attr[1] << 24) | (attr[2] << 16) | (attr[3] << 8) | attr[4]
                events.append({"type": "power_meter", "tid": tid, "metric": "energy_raw", "value": meter.energy_raw})
            elif metric == 0x05:
                meter.power_factor = round(val16 / 100.0, 2)
                events.append({"type": "power_meter", "tid": tid, "metric": "power_factor", "value": meter.power_factor})
            elif metric == 0x06:
                t = round(val16 / 100.0, 2)
                if attr[1] == 0x01:
                    t = -t
                meter.temp_c = t
                events.append({"type": "power_meter", "tid": tid, "metric": "temp_c", "value": meter.temp_c})
            elif metric == 0x08:
                meter.freq_hz = round(val16 / 100.0, 2)
                events.append({"type": "power_meter", "tid": tid, "metric": "freq_hz", "value": meter.freq_hz})
            return events

        if sub_cmd == 0x1F and family == FAM_METER and len(attr) >= 5:
            meter = self.power_meters.setdefault(tid, PowerMeterState())
            metric = attr[0]
            val16 = (attr[3] << 8) | attr[4]
            if metric == 0xA0:
                meter.overcurrent_limit_a = val16
            elif metric == 0xA1:
                meter.undervoltage_limit_v = val16
            elif metric == 0xA2:
                meter.overvoltage_limit_v = val16
            events.append({"type": "power_meter_cfg", "tid": tid})
            return events

        if sub_cmd == 0x1F and family == FAM_F1F2 and len(attr) >= 5 and attr[0] == 0xD2:
            meter = self.power_meters.setdefault(tid, PowerMeterState())
            meter.power_limit_w = (attr[3] << 8) | attr[4]
            events.append({"type": "power_meter_cfg", "tid": tid})
            return events

        # 4. Multi-metric environmental sensors: family 0x32
        # Firmware decompiled_annotated.c:
        #   - K8pro routes 2..9 (L31034-31113)
        #   - 8-in-1 env monitor (0x001D) routes 0x21..0x27 & mirror 0x41..0x47 (L32846-32944, L14417-14484):
        #       0x21/0x41=temp, 0x22/0x42=hum, 0x23/0x43=lux, 0x24/0x44=pm25,
        #       0x25/0x45=co2, 0x26/0x46=voc (dec100), 0x27/0x47=noise_db (LAB_0800f888 single-byte attr[1]).
        if sub_cmd in _STATE_SUBCMDS and family == FAM_ENV_SENSOR and len(attr) >= 4:
            env = self.env_sensors.setdefault(tid, EnvSensorState())
            dec = round(attr[1] + attr[2] / 100.0, 2)
            dec100 = attr[1] * 100 + attr[2]
            if route in (2, 0x21, 0x41):
                if attr[0] & 0x01:
                    dec = -dec
                env.temp_c = dec
                events.append({"type": "env_sensor", "tid": tid, "metric": "temp_c", "value": env.temp_c})
            elif route in (3, 0x22, 0x42):
                env.humidity_pct = dec
                events.append({"type": "env_sensor", "tid": tid, "metric": "humidity_pct", "value": env.humidity_pct})
            elif route in (4, 0x23, 0x43):
                # Firmware frame_5a_builder_dispatch L14441-14459 (LAB_0800f86a):
                # lux packs attr[1] = val // 100, attr[2] = val % 100.
                env.illuminance_lux = dec100
                events.append({"type": "env_sensor", "tid": tid, "metric": "illuminance_lux", "value": env.illuminance_lux})
            elif route in (5, 0x24, 0x44):
                env.pm25 = dec100
                events.append({"type": "env_sensor", "tid": tid, "metric": "pm25", "value": env.pm25})
            elif route in (6, 0x25, 0x45):
                env.co2 = dec100
                events.append({"type": "env_sensor", "tid": tid, "metric": "co2", "value": env.co2})
            elif route in (7, 0x26, 0x46):
                env.voc = attr[1] if (route == 7 and attr[2] == 0 and attr[1] > 0) else dec100
                events.append({"type": "env_sensor", "tid": tid, "metric": "voc", "value": env.voc})
            elif route == 8:
                env.hcho = dec100
                events.append({"type": "env_sensor", "tid": tid, "metric": "hcho", "value": env.hcho})
            elif route in (0x27, 0x47):
                # Firmware LAB_0800f888 packs single-byte noise (dB) into attr[1] with attr[2] = 0.
                env.noise_db = attr[1]
                events.append({"type": "env_sensor", "tid": tid, "metric": "noise_db", "value": env.noise_db})
            elif route == 9:
                env.pm10 = dec100
                events.append({"type": "env_sensor", "tid": tid, "metric": "pm10", "value": env.pm10})
            return events

        # 5. Central AC / VRF: family 0x15
        if sub_cmd in _STATE_SUBCMDS and family == FAM_AC and len(attr) >= 4:
            valid_report = sub_cmd == 0x81 and valid_ac_report(route, attr[2], attr[3])
            if valid_report:
                self.ac_session_routes.setdefault(tid, set()).add(route)
                self.known_ac_routes.add((tid, route))
            is_new_route = (tid, route) not in self.ac_zones
            zone = self.ac_zones.setdefault((tid, route), ClimateZoneState())
            if route not in term.ac_routes:
                term.ac_routes.append(route)
            op, val = attr[2], attr[3]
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
            elif op == AC_OP_ERROR:
                zone.error_code = f"{attr[1]:02X}{val:02X}"
            else:
                return events
            events.append({
                "type": "ac_zone", "tid": tid, "route": route, "op": op, "val": val,
                "is_new": is_new_route, "valid_report": valid_report,
            })
            return events

        # 6. Central floor heating: family 0x16 (op=0x04 wire polarity inverted: 0=ON, 1=OFF)
        if sub_cmd in _STATE_SUBCMDS and family == FAM_FLOOR_HEAT and len(attr) >= 4:
            is_new_route = (tid, route) not in self.floor_zones
            zone = self.floor_zones.setdefault((tid, route), ClimateZoneState())
            if route not in term.floor_routes:
                term.floor_routes.append(route)
            op = attr[1]
            val16 = (attr[2] << 8) | attr[3]
            if op == FLOOR_OP_POWER:
                zone.power_on = (val16 & 0xFF) == 0
            elif op == FLOOR_OP_MODE:
                zone.mode = val16 & 0xFF
            elif op == FLOOR_OP_TARGET_TEMP:
                zone.target_temp_c = round(val16 / 10.0, 1) if val16 > 50 else float(val16)
            elif op == FLOOR_OP_ROOM_TEMP:
                zone.room_temp_c = round(val16 / 10.0, 1) if val16 > 50 else float(val16)
            elif op == FLOOR_OP_VALVE:
                zone.valve_on = (val16 & 0xFF) != 0
            elif op == FLOOR_OP_PANEL_LOCK:
                zone.panel_lock = val16 & 0xFF
            else:
                return events
            events.append(
                {"type": "floor_zone", "tid": tid, "route": route, "op": op, "val": val16, "is_new": is_new_route}
            )
            return events

        # 7. Central fresh air / ERV: family 0x17
        if sub_cmd in _STATE_SUBCMDS and family == FAM_FRESH_AIR and len(attr) >= 4:
            is_new = (tid, route) not in self.fresh_airs
            fa = self.fresh_airs.setdefault((tid, route), FreshAirState())
            if route not in term.fresh_air_routes:
                term.fresh_air_routes.append(route)
            op = attr[1]
            val16 = (attr[2] << 8) | attr[3]
            val8 = val16 & 0xFF
            if op == 0x01:
                fa.online = val8 != 0
            elif op == FA_OP_POWER:
                fa.power_on = val8 != 0
            elif op == FA_OP_MODE:
                fa.mode = val8
            elif op == FA_OP_FAN:
                fa.fan_speed = val8
            elif op == FA_OP_BYPASS:
                fa.bypass = val8
            elif op == FA_OP_AUX_HEAT:
                fa.aux_heat = val8 != 0
            elif op == FA_OP_TARGET_HUM:
                fa.target_hum = val8
            elif op == FA_OP_TARGET_TEMP:
                fa.target_temp_c = round(val16 / 10.0, 1) if val16 > 50 else float(val16)
            elif op == FA_OP_PM25:
                fa.pm25 = val16
            elif op == FA_OP_CO2:
                fa.co2 = val16
            elif op == FA_OP_ROOM_TEMP:
                fa.room_temp_c = round(val16 / 10.0, 1) if val16 > 50 else float(val16)
            elif op == FA_OP_HUMIDITY:
                fa.humidity_pct = val8
            elif op == FA_OP_PANEL_LOCK:
                fa.panel_lock = val8
            else:
                return events
            events.append({"type": "fresh_air", "tid": tid, "route": route, "op": op, "val": val16, "is_new": is_new})
            return events

        # 8. Background music: family 0x18 (scalar + variable-length track title L14494)
        if sub_cmd in _STATE_SUBCMDS and family == FAM_MUSIC and len(attr) >= 4:
            if not 1 <= route <= 64:
                return events
            title = decode_music_track_title(attr)
            if attr[2] in (0x40, MUS_OP_TITLE) and title is None:
                return events
            is_new = (tid, route) not in self.music_zones
            mu = self.music_zones.setdefault((tid, route), MusicZoneState())
            if route not in term.music_routes:
                term.music_routes.append(route)
            op, val = attr[2], attr[3]
            if title is not None:
                mu.track_title = title
            else:
                if op == MUS_OP_POWER:
                    mu.power_on = val != 0
                elif op == MUS_OP_SOURCE:
                    mu.source = val
                elif op == MUS_OP_VOLUME:
                    mu.volume = min(100, val)
                elif op == MUS_OP_PLAY_MODE:
                    mu.play_mode = val
                elif op == MUS_OP_MUTE:
                    mu.muted = val != 0
                elif op == MUS_OP_TREBLE:
                    mu.treble = val
                elif op == MUS_OP_BASS:
                    mu.bass = val
                elif op == MUS_OP_EFFECT:
                    mu.effect = val
                elif op == MUS_OP_PLAY_STATE and val in (0, 1, 2):
                    mu.playback_state = val
            events.append({"type": "music", "tid": tid, "route": route, "op": op, "val": val, "is_new": is_new})
            return events

        # 9. RGBW color light: family 0x19 (FUN_080258d4 + frame_5a_builder_dispatch L14558)
        if sub_cmd in _STATE_SUBCMDS and family == FAM_RGBW and len(attr) >= 4:
            is_new = (tid, route) not in self.rgbws
            rg = self.rgbws.setdefault((tid, route), RGBWState())
            if route not in term.rgbw_routes:
                term.rgbw_routes.append(route)
            op = attr[0]
            val = attr[3]
            if op == RGBW_OP_RGB:
                rg.r, rg.g, rg.b = attr[1], attr[2], attr[3]
                rg.on = (rg.r > 0 or rg.g > 0 or rg.b > 0 or bool(rg.brightness))
            elif op in (RGBW_OP_TWO_BYTE, RGBW_OP_CCT):
                val = (attr[2] << 8) | attr[3]
                rg.cct_kelvin = val
            elif op == RGBW_OP_BRIGHTNESS:
                rg.brightness = 100 if val == 0xFF else min(100, val)
                rg.on = rg.brightness > 0
            elif op == RGBW_OP_MODE:
                rg.mode = val
            events.append({"type": "rgbw", "tid": tid, "route": route, "op": op, "val": val, "is_new": is_new})
            return events

        # 10. Motorized curtains / blinds: family 0x21 & 0x22
        if sub_cmd in _STATE_SUBCMDS and family in (FAM_CURTAIN, FAM_CURTAIN_GRP) and len(attr) >= 4:
            is_new_route = (tid, route) not in self.curtains
            curtain = self.curtains.setdefault((tid, route), CurtainState())
            if route not in term.curtain_routes:
                term.curtain_routes.append(route)
            op, val = attr[2], attr[3]
            if op == CURTAIN_OP_POSITION:
                curtain.raw_action = val
                if val <= 100:
                    curtain.position = val
                    curtain.moving = False
                elif val == CURTAIN_VAL_STOP:
                    curtain.moving = False
                elif val == CURTAIN_VAL_OPEN:
                    if sub_cmd == 0x81:
                        curtain.position = 100
                        curtain.moving = False
                    else:
                        curtain.moving = True
                elif val == CURTAIN_VAL_CLOSE:
                    if sub_cmd == 0x81:
                        curtain.position = 0
                        curtain.moving = False
                    else:
                        curtain.moving = True
            elif op == CURTAIN_OP_TILT:
                curtain.tilt = val
            elif op == 0x01:
                curtain.online = val != 0
            else:
                return events
            events.append({"type": "curtain", "tid": tid, "route": route, "op": op, "val": val, "is_new": is_new_route})
            return events

        # 11. Security / binary sensor zones: family 0x31
        if sub_cmd in _STATE_SUBCMDS and family == FAM_SECURITY and len(attr) >= 4:
            is_new = (tid, route) not in self.security_zones
            sec = self.security_zones.setdefault((tid, route), SecurityZoneState())
            if route not in term.security_zones:
                term.security_zones.append(route)
            op, val = attr[2], attr[3]
            if op == SEC_OP_ARM:
                sec.armed = val != 0
            elif op == SEC_OP_BATTERY:
                sec.battery_pct = min(100, val)
            else:
                sec.triggered = val != 0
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
            if op == PANEL_OP_CLIMATE_BIND and len(attr) >= 12:
                bound = attr[1] != 0x02
                climate_type = attr[2]
                target_tid = attr[3:11].hex().upper()
                zone_route = attr[11]
                if climate_type in PANEL_CLIMATE_TYPE_MAP:
                    cb = PanelClimateBinding(
                        panel_tid=tid,
                        climate_type=climate_type,
                        bound=bound,
                        target_tid=target_tid,
                        route=zone_route,
                        updated_at=datetime.now().isoformat(timespec="seconds"),
                    )
                    if bound:
                        self.panel_climate_bindings[(tid, climate_type)] = cb
                    else:
                        self.panel_climate_bindings.pop((tid, climate_type), None)
                    events.append(
                        {
                            "type": "panel_climate_bind",
                            "tid": tid,
                            "route": climate_type,
                            "op": op,
                            "climate_type": climate_type,
                            "bound": bound,
                            "target_tid": target_tid,
                            "zone_route": zone_route,
                            "val": (1 if bound else 0) | (zone_route << 8),
                        }
                    )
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

        # 12. Universal raw fallback for any other family (0x41/0x51/0x62/0x71/future)
        if sub_cmd in _STATE_SUBCMDS:
            raw_dev = self.raw_devices.setdefault((tid, family, route), RawDeviceState(family=family, route=route))
            raw_dev.last_attr = bytes(attr)
            events.append(
                {"type": "raw", "tid": tid, "family": family, "route": route, "attr_hex": attr.hex().upper()}
            )
            return events

        return events
