"""Constants, universal hardware catalog, and dynamic terminal models for ThinkHome Local (v0.5.0)."""
from __future__ import annotations

from dataclasses import dataclass, field

DOMAIN = "thinkhome_p9s"

DEFAULT_PORT = 3030
DEFAULT_DISCOVERY_WINDOW_SECONDS = 45.0
AC_SCAN_WINDOW_SECONDS = 90.0
# Captures show heartbeat intervals of 20–25 s. Check on demand before the
# 48 s background read timeout, without adding probes to the bus.
CONTROL_HEARTBEAT_LIMIT = 27.0
CONTROL_READY_TIMEOUT = 12.0
DEFAULT_DISCOVERY_SCAN_SECONDS = 30.0
DEFAULT_DISCOVERY_POST_SECONDS = 10.0

# Gateway identity and learned protocol preference. Devices are discovered live.
CONF_SHORT_ACK_COORD = "short_ack_coord"
CONF_COORD_ID = "coord_id"
CONF_SUBNET = "subnet"

# ConfigEntry options keys
CONF_READ_ONLY = "read_only"
CONF_RESCAN_NOW = "rescan_now"
CONF_AC_SCAN_ONCE = "ac_scan_once"

PLATFORMS: tuple[str, ...] = (
    "binary_sensor",
    "light",
    "number",
    "switch",
    "sensor",
    "climate",
    "cover",
    "fan",
    "media_player",
    "lock",
    "button",
    "select",
)

# Wire family codes (P9S firmware frame_5a_parser 0x080137E0 & frame_5a_builder_dispatch 0x0800F344)
FAM_SWITCH = 0x11
FAM_DIMMER = 0x12
FAM_THERMOSTAT = 0x13
FAM_MACHINERY_AIR = 0x14
FAM_AC = 0x15
FAM_FLOOR_HEAT = 0x16
DEFAULT_FLOOR_ROUTES = (1, 2, 3, 4)  # P9X-DN can be silent until the first control.
FAM_FRESH_AIR = 0x17
FAM_MUSIC = 0x18
FAM_RGBW = 0x19        # FUN_080258d4: RGBW color light (NOT generic door lock!)
FAM_CURTAIN = 0x21
# ThinkHome.Application.dll treats family 0x22 as the legacy wired electric lock.
FAM_LEGACY_LOCK = 0x22
FAM_SECURITY = 0x31
FAM_ENV_SENSOR = 0x32
FAM_METER = 0x39
FAM_KEYPAD_10 = 0x41
FAM_KEYPAD_15 = 0x51
FAM_PANEL_BIND = 0x61    # sel=0x0F sub=0/3: K8pro/panel physical key binding, learning, LED, & virtual key press (0x81)
FAM_PANEL_SYNC = 0x62
FAM_PANEL_BIND_EXT = 0x64
FAM_IR = 0x71
# ThinkHome.Application.dll calls this the terminal base/system family: D1-D5/DA/DB.
FAM_SYSTEM_BASE = 0x91
FAM_F1F2 = FAM_SYSTEM_BASE  # backward-compatible alias
FAM_SCENE_PROG = 0x92  # sel=0x0F, 18B scene table upload (FUN_0800a83c)

# Hardware type codes returned by P9S CMD 0x07 subtype 5 (firmware + live-verified)
HW_TYPE_RELAY_8CH_A = 0x0005
HW_TYPE_SWITCH_3CH = 0x0007
HW_TYPE_DIMMER_4CH = 0x0009
HW_TYPE_BREAKER_A = 0x000A
HW_TYPE_P8C = 0x000B
HW_TYPE_BREAKER_C = 0x000C
HW_TYPE_RGBW_2CH = 0x000D
HW_TYPE_DIMMER_8CH = 0x000E
HW_TYPE_DIMMER_DALI = 0x000F
HW_TYPE_K8PRO = 0x0013
HW_TYPE_SECURITY = 0x0015
HW_TYPE_PANEL_16 = 0x0016
HW_TYPE_DIMMER_CCT = 0x0017
HW_TYPE_P4DC = 0x0018
HW_TYPE_P9C = 0x001A
HW_TYPE_P9C_3P = 0x001B
HW_TYPE_ENV_SENSOR = 0x001D
HW_TYPE_P9S = 0x0038
HW_TYPE_PANEL_TOUCH = 0x0057
HW_TYPE_P9X_KT = 0x0080
HW_TYPE_P9X_DN = 0x0081
HW_TYPE_P9X_XF = 0x0082
HW_TYPE_P9X_YY = 0x0083
HW_TYPE_P9X_CL = 0x0084

BREAKER_HW_TYPES: frozenset[int] = frozenset({HW_TYPE_P9C, HW_TYPE_P9C_3P, HW_TYPE_BREAKER_A, HW_TYPE_BREAKER_C})
DIMMER_HW_TYPES: frozenset[int] = frozenset(
    {HW_TYPE_DIMMER_4CH, HW_TYPE_DIMMER_8CH, HW_TYPE_DIMMER_DALI, HW_TYPE_DIMMER_CCT, HW_TYPE_P4DC}
)
PANEL_HW_TYPES: frozenset[int] = frozenset({HW_TYPE_K8PRO, HW_TYPE_PANEL_16})

# K8pro / Wall panel display & climate-binding rules (family 0x62, sel=0x0F TX / sub=0x1F RX; firmware FUN_0800adf4)
PANEL_OP_CLIMATE_BIND = 0xA0  # Per-K8pro built-in HVAC screen binding (AC=1 / Floor=2 / FreshAir=3)
PANEL_OP_SHOW_ITEM = 0xA1     # Per-K8pro screen display toggle (payload: [0x01=ON|0x02=OFF, item_id])
PANEL_OP_NIGHT_MODE = 0xA3    # Global night/indicator display rule (target=coord_id/slot0, payload: [0x00, mode])
PANEL_OP_BG_COLOR = 0xA4      # Global panel backlight RGB color (7-bit 0..127, payload: [0x00, R7, G7, B7])
PANEL_OP_IND_COLOR = 0xA5     # Global panel button indicator RGB color (7-bit 0..127, payload: [0x00, R7, G7, B7])

PANEL_CLIMATE_TYPE_AC = 0x01
PANEL_CLIMATE_TYPE_FLOOR = 0x02
PANEL_CLIMATE_TYPE_FRESH_AIR = 0x03

PANEL_CLIMATE_TYPE_MAP: dict[int, str] = {
    PANEL_CLIMATE_TYPE_AC: "ac",
    PANEL_CLIMATE_TYPE_FLOOR: "floor_heat",
    PANEL_CLIMATE_TYPE_FRESH_AIR: "fresh_air",
}
NAME_TO_PANEL_CLIMATE_TYPE: dict[str, int] = {
    "ac": PANEL_CLIMATE_TYPE_AC,
    "空调": PANEL_CLIMATE_TYPE_AC,
    "中央空调": PANEL_CLIMATE_TYPE_AC,
    "floor_heat": PANEL_CLIMATE_TYPE_FLOOR,
    "floor": PANEL_CLIMATE_TYPE_FLOOR,
    "地暖": PANEL_CLIMATE_TYPE_FLOOR,
    "fresh_air": PANEL_CLIMATE_TYPE_FRESH_AIR,
    "新风": PANEL_CLIMATE_TYPE_FRESH_AIR,
}

# K8pro / Wall panel physical button dynamic binding (family 0x61, sel=0x0F TX / sub=0x1F & 0x81 RX; firmware FUN_08009cb8)
PANEL_BIND_SUB_KEY = 0x00         # 5B payload: [target_type, arg1, arg2, key_num(1..10), gesture]
PANEL_BIND_SUB_LED = 0x03         # 9B payload: [key_num(1..10), 0x01, 0..0, on_off]

PANEL_BIND_OP_BIND = 0x01         # Bind key (key_num>0) or enter ~30s learning mode (key_num=0) -> internal 0x41
PANEL_BIND_OP_UNBIND = 0x02       # Clear key binding (key_num>0) -> internal 0x42
PANEL_BIND_OP_PRESS5 = 0x03       # Gesture-5 key event -> internal 0x43
PANEL_BIND_OP_CANCEL_LEARN = 0x04 # Cancel learning mode (host_tid, key_num=0) -> internal 0x44
PANEL_BIND_OP_GLOBAL_CFG = 0x05   # Global binding enable -> internal 0x45

PANEL_TARGET_SWITCH = 0x10        # Switch / Light / P8C / P9C / Dimmer / RGBW / 3ch relay
PANEL_TARGET_CURTAIN = 0x20       # Motorized curtain (P9X-CL: arg1=route, arg2=1:open/2:stop/3:close)
PANEL_TARGET_HA_EVENT = 0x30      # Virtual HA button trigger (pushes CMD 0x90 sub=0x81 fam=0x61 on press)
PANEL_TARGET_DIMMER = 0x40        # Dimmer brightness channel
PANEL_TARGET_CCT = 0x50           # Color temp channel
PANEL_TARGET_LOCAL_SCENE = 0x60   # P9S local hardware scene (arg1=scene_id 1..64)

PANEL_TARGET_TYPE_MAP: dict[int, str] = {
    PANEL_TARGET_SWITCH: "switch",
    PANEL_TARGET_CURTAIN: "curtain",
    PANEL_TARGET_HA_EVENT: "ha_event",
    PANEL_TARGET_DIMMER: "dimmer",
    PANEL_TARGET_CCT: "cct",
    PANEL_TARGET_LOCAL_SCENE: "local_scene",
}
NAME_TO_PANEL_TARGET_TYPE: dict[str, int] = {
    "switch": PANEL_TARGET_SWITCH,
    "light": PANEL_TARGET_SWITCH,
    "relay": PANEL_TARGET_SWITCH,
    "开关": PANEL_TARGET_SWITCH,
    "灯光": PANEL_TARGET_SWITCH,
    "curtain": PANEL_TARGET_CURTAIN,
    "窗帘": PANEL_TARGET_CURTAIN,
    "ha_event": PANEL_TARGET_HA_EVENT,
    "event": PANEL_TARGET_HA_EVENT,
    "virtual": PANEL_TARGET_HA_EVENT,
    "虚拟按键": PANEL_TARGET_HA_EVENT,
    "dimmer": PANEL_TARGET_DIMMER,
    "调光": PANEL_TARGET_DIMMER,
    "cct": PANEL_TARGET_CCT,
    "色温": PANEL_TARGET_CCT,
    "local_scene": PANEL_TARGET_LOCAL_SCENE,
    "scene": PANEL_TARGET_LOCAL_SCENE,
    "本地场景": PANEL_TARGET_LOCAL_SCENE,
}

PANEL_CURTAIN_ACTION_OPEN = 0x01
PANEL_CURTAIN_ACTION_STOP = 0x02
PANEL_CURTAIN_ACTION_CLOSE = 0x03
PANEL_CURTAIN_ACTION_MAP: dict[int, str] = {
    PANEL_CURTAIN_ACTION_OPEN: "open",
    PANEL_CURTAIN_ACTION_STOP: "stop",
    PANEL_CURTAIN_ACTION_CLOSE: "close",
}
NAME_TO_PANEL_CURTAIN_ACTION: dict[str, int] = {
    "open": PANEL_CURTAIN_ACTION_OPEN,
    "开": PANEL_CURTAIN_ACTION_OPEN,
    "打开": PANEL_CURTAIN_ACTION_OPEN,
    "stop": PANEL_CURTAIN_ACTION_STOP,
    "停": PANEL_CURTAIN_ACTION_STOP,
    "暂停": PANEL_CURTAIN_ACTION_STOP,
    "close": PANEL_CURTAIN_ACTION_CLOSE,
    "关": PANEL_CURTAIN_ACTION_CLOSE,
    "关闭": PANEL_CURTAIN_ACTION_CLOSE,
}

PANEL_GESTURE_SINGLE = 0x01
PANEL_GESTURE_DOUBLE = 0x02
PANEL_GESTURE_LONG = 0x03
PANEL_GESTURE_QUAD = 0x04
PANEL_GESTURE_RELEASE = 0xF0

PANEL_GESTURE_MAP: dict[int, str] = {
    PANEL_GESTURE_SINGLE: "single",
    PANEL_GESTURE_DOUBLE: "double",
    PANEL_GESTURE_LONG: "long",
    PANEL_GESTURE_QUAD: "quad",
    PANEL_GESTURE_RELEASE: "release",
}
NAME_TO_PANEL_GESTURE: dict[str, int] = {
    "single": PANEL_GESTURE_SINGLE,
    "click": PANEL_GESTURE_SINGLE,
    "单击": PANEL_GESTURE_SINGLE,
    "短按": PANEL_GESTURE_SINGLE,
    "double": PANEL_GESTURE_DOUBLE,
    "双击": PANEL_GESTURE_DOUBLE,
    "long": PANEL_GESTURE_LONG,
    "长按": PANEL_GESTURE_LONG,
    "quad": PANEL_GESTURE_QUAD,
    "四击": PANEL_GESTURE_QUAD,
    "release": PANEL_GESTURE_RELEASE,
    "释放": PANEL_GESTURE_RELEASE,
}

EVENT_ENERGY_QUERY = "thinkhome_p9s_energy_query"
EVENT_WORK_REMINDER = "thinkhome_p9s_work_reminder"
EVENT_SECURITY = "thinkhome_p9s_security"
EVENT_PANEL_BUTTON_PRESS = "thinkhome_p9s_button_press"
STORAGE_KEY_BINDINGS = "thinkhome_p9s_panel_bindings"
STORAGE_VERSION_BINDINGS = 1

PANEL_ITEM_POWER = 0x01      # 显示用电量 (RS-485 reg 0x11，待实机核对)
PANEL_ITEM_TEMP = 0x03       # 显示温度 (RS-485 reg 0x12)
PANEL_ITEM_TIME = 0x04       # 显示时间 (RS-485 reg 0x13)

PANEL_NIGHT_OFF = 0x00             # 关闭指示灯
PANEL_NIGHT_ALWAYS_ON = 0x01       # 始终显示
PANEL_NIGHT_DIM_AT_NIGHT = 0x02    # 夜间不显示 (18:00-06:00)
PANEL_NIGHT_WHEN_DEVICE_ON = 0x04  # 设备开时显示

PANEL_NIGHT_MODE_MAP: dict[int, str] = {
    PANEL_NIGHT_OFF: "关闭指示灯",
    PANEL_NIGHT_ALWAYS_ON: "始终显示",
    PANEL_NIGHT_WHEN_DEVICE_ON: "设备开时显示",
    PANEL_NIGHT_DIM_AT_NIGHT: "夜间不显示 (18:00-06:00)",
}
PANEL_NIGHT_MODE_KEY_MAP: dict[int, str] = {
    PANEL_NIGHT_OFF: "off",
    PANEL_NIGHT_ALWAYS_ON: "always_on",
    PANEL_NIGHT_WHEN_DEVICE_ON: "when_device_on",
    PANEL_NIGHT_DIM_AT_NIGHT: "night_off",
}
NAME_TO_PANEL_NIGHT_MODE: dict[str, int] = {
    **{v: k for k, v in PANEL_NIGHT_MODE_MAP.items()},
    **{v: k for k, v in PANEL_NIGHT_MODE_KEY_MAP.items()},
}


@dataclass(frozen=True)
class HardwareProfile:
    hw_type: int
    product: str
    model: str
    display_name: str
    channels: int = 0


HW_TYPE_CATALOG: dict[int, HardwareProfile] = {
    HW_TYPE_P9S: HardwareProfile(
        HW_TYPE_P9S, "P9S", "P9S (THP-H9SGD)", "ThinkHome 主机", channels=0
    ),
    HW_TYPE_RELAY_8CH_A: HardwareProfile(
        HW_TYPE_RELAY_8CH_A, "P8C", "P8C (0x0005)", "ThinkHome 8路灯控", channels=8
    ),
    HW_TYPE_P8C: HardwareProfile(
        HW_TYPE_P8C, "P8C", "P8C (THP-S8)", "ThinkHome P8C 8路灯控", channels=8
    ),
    HW_TYPE_BREAKER_A: HardwareProfile(
        HW_TYPE_BREAKER_A, "P9C", "P9C (0x000A)", "ThinkHome 智能断路器", channels=1
    ),
    HW_TYPE_BREAKER_C: HardwareProfile(
        HW_TYPE_BREAKER_C, "P9C", "P9C (0x000C)", "ThinkHome 智能断路器", channels=1
    ),
    HW_TYPE_P9C: HardwareProfile(
        HW_TYPE_P9C, "P9C", "P9C (THP-H9C2)", "ThinkHome P9C 智能断路器", channels=1
    ),
    HW_TYPE_P4DC: HardwareProfile(
        HW_TYPE_P4DC, "P4DC", "P4DC (0x0018)", "ThinkHome P4DC 四路调光控制器", channels=4
    ),
    HW_TYPE_DIMMER_4CH: HardwareProfile(
        HW_TYPE_DIMMER_4CH, "DIMMER", "DIMMER-4CH (0x0009)", "ThinkHome 4路调光控制器", channels=4
    ),
    HW_TYPE_RGBW_2CH: HardwareProfile(
        HW_TYPE_RGBW_2CH, "RGBW", "RGBW-2CH (0x000D)", "ThinkHome RGBW 彩光控制器", channels=2
    ),
    HW_TYPE_DIMMER_8CH: HardwareProfile(
        HW_TYPE_DIMMER_8CH, "DIMMER", "DIMMER-8CH (0x000E)", "ThinkHome 8路调光控制器", channels=8
    ),
    HW_TYPE_DIMMER_DALI: HardwareProfile(
        HW_TYPE_DIMMER_DALI, "DIMMER", "DIMMER-DALI (0x000F)", "ThinkHome DALI 调光控制器", channels=0
    ),
    HW_TYPE_DIMMER_CCT: HardwareProfile(
        HW_TYPE_DIMMER_CCT, "DIMMER-CCT", "DIMMER-CCT (0x0017)", "ThinkHome 双色温调光控制器", channels=2
    ),
    HW_TYPE_K8PRO: HardwareProfile(
        HW_TYPE_K8PRO, "K8pro", "K8pro (THB-S10-2)", "ThinkHome K8pro 环境面板", channels=0
    ),
    HW_TYPE_SECURITY: HardwareProfile(
        HW_TYPE_SECURITY, "SECURITY", "SECURITY (0x0015)", "ThinkHome 安防模块", channels=0
    ),
    HW_TYPE_PANEL_16: HardwareProfile(
        HW_TYPE_PANEL_16, "K8pro", "Panel (0x0016)", "ThinkHome 墙壁环境面板", channels=0
    ),
    HW_TYPE_ENV_SENSOR: HardwareProfile(
        HW_TYPE_ENV_SENSOR, "ENV-8IN1", "ENV-8IN1 (0x001D)", "ThinkHome 8合1环境监测器", channels=0
    ),
    HW_TYPE_PANEL_TOUCH: HardwareProfile(
        HW_TYPE_PANEL_TOUCH, "PANEL-X", "PANEL-X (0x0057)", "ThinkHome 多功能触控面板", channels=0
    ),
    HW_TYPE_P9X_KT: HardwareProfile(
        HW_TYPE_P9X_KT, "P9X-KT", "P9X-KT (THK-162K)", "ThinkHome 中央空调", channels=0
    ),
    HW_TYPE_P9X_DN: HardwareProfile(
        HW_TYPE_P9X_DN, "P9X-DN", "P9X-DN", "ThinkHome 中央地暖", channels=0
    ),
    HW_TYPE_P9X_XF: HardwareProfile(
        HW_TYPE_P9X_XF, "P9X-XF", "P9X-XF", "ThinkHome 中央新风", channels=0
    ),
    HW_TYPE_P9X_YY: HardwareProfile(
        HW_TYPE_P9X_YY, "P9X-YY", "P9X-YY", "ThinkHome 背景音乐", channels=0
    ),
    HW_TYPE_P9X_CL: HardwareProfile(
        HW_TYPE_P9X_CL, "P9X-CL", "P9X-CL", "ThinkHome 电动窗帘", channels=0
    ),
}

# P9X-KT mode value -> HA HVACMode string (firmware 0x08019864 & 0x0801B054 verified symmetric)
AC_MODE_MAP: dict[int, str] = {
    1: "heat",
    2: "cool",
    3: "fan_only",
    4: "auto",
    5: "fan_only",  # Translator: 05 换气清净 / ventilation
    6: "dry",
}
# HA's fan_only control maps to mode 3; mode 5 is feedback-only unless the
# caller sends a raw control value (AC_MODE_MAP retains the label mapping).
HVAC_TO_AC_MODE: dict[str, int] = {"heat": 1, "cool": 2, "fan_only": 3, "auto": 4, "dry": 6}
AC_MODE_RAW_LABELS: dict[int, str] = {
    1: "制热",
    2: "制冷",
    3: "送风",
    4: "自动",
    5: "换气清净",
    6: "除湿",
}

# ThinkHome_CommandTranslator.AirConditionerCommand labels these wire values as
# auto/high/medium/low/very_high/very_low. Known PX classes use the more specific
# PX_FAN_MAPS table below; this is the safe generic fallback.
AC_FAN_MAP: dict[int, str] = {
    0: "auto",
    1: "high",
    2: "medium",
    3: "low",
    4: "very_high",
    5: "very_low",
}
# PX classes from the Ebrain catalog, speed labels from DeviceBaseCmds key 48.
# Only assign physical labels where the source explicitly gives a direction.
# Numbered speeds (e.g. Daikin 9005) retain the existing behavior.
_PX_SPEED_NAMES = ("auto", "high", "medium", "low", "very_high", "very_low", "turbo", "quiet")
PX_FAN_MAPS = {
    class_no: {i: _PX_SPEED_NAMES[i] for i in values}
    for classes, values in (
        ("9008 9025 9065 9075 9085 9205 9245 9255 9285 9295 9325", (0, 1, 2, 3)),
        ("9011 9315", (1, 2, 3, 4)),
        ("9012 9115 9125 9155 9185", (1, 2, 3)),
        ("9015 9045", (0, 1, 2, 3, 5)),
        ("9035 9105 9195", (0, 1, 2, 3, 4, 5)),
        ("9055", (0, 1, 2, 3, 4)),
        ("9215", (1, 2, 3, 6, 7)),
        ("9265", (0, 1, 2, 3, 7)),
        ("9275", (0, 1, 2, 3, 4, 5, 6, 7)),
    )
    for class_no in classes.split()
}

AC_SWING_MAP: dict[int, str] = {
    0: "pos_0",
    1: "pos_1",
    2: "pos_2",
    3: "pos_3",
    4: "pos_4",
    5: "pos_5",
    6: "stop",
    7: "swing",
    8: "auto",
    9: "swing_vertical",
    10: "swing_horizontal",
}
SWING_TO_AC_WIND: dict[str, int] = {v: k for k, v in AC_SWING_MAP.items()}

# P9X-XF Fresh Air / ERV mode & fan mappings (family 0x17).
# Labels and numeric values come from ThinkHome_CommandTranslator.FreshAirCommand.
FA_MODE_MAP: dict[int, str] = {
    1: "standby",
    2: "auto",
    3: "external_circulation",
    4: "internal_circulation",
    5: "sterilize",
    6: "manual",
    7: "strong",
    8: "economy",
    9: "ventilation",
    10: "exhaust",
    11: "spring_autumn",
    12: "antifreeze",
    13: "heat_exchange",
    14: "normal",
}
PRESET_TO_FA_MODE: dict[str, int] = {v: k for k, v in FA_MODE_MAP.items()}

# 0x30 supply-fan values: 1 high, 2 medium, 3 low, 4 stop, 5 auto.
FA_FAN_MAP: dict[int, str] = {
    0: "unknown",
    1: "high",
    2: "medium",
    3: "low",
    4: "stop",
    5: "auto",
}
SPEED_TO_FA_FAN: dict[str, int] = {
    "high": 1,
    "medium": 2,
    "low": 3,
    "stop": 4,
    "auto": 5,
}

# Floor-heating mode values from ThinkHome_CommandTranslator.FloorHeatingCommand.
FLOOR_MODE_MAP: dict[int, str] = {
    0: "auto",
    1: "manual",
    2: "temporary",
    3: "locked",
    4: "unlocked",
}
FLOOR_PANEL_LOCK_MAP: dict[int, str] = {
    0: "unlocked",
    1: "half_locked",
    2: "fully_locked",
}

# P9X-YY Background Music source labels (family 0x18)
MUSIC_SOURCE_MAP: dict[int, str] = {
    1: "Local",
    2: "Bluetooth",
    3: "AUX",
    4: "Cloud / Network",
    5: "FM Radio",
    6: "USB / TF",
}
# DeviceBaseCmds key 32. AVR and projector share HDMI1..4.
PX_AV_SOURCES = {
    "9169": {i + 26: name for i, name in enumerate(
        ("HDMI1", "HDMI2", "HDMI3", "HDMI4", "HDMI5", "HDMI6", "A", "B", "C", "D")
    )},
    "9179": {i + 26: f"HDMI{i + 1}" for i in range(4)},
    "9159": {},
    "9189": {},
}

# P9X-CL curtain action values (firmware 0x08009480 L7310-7320 & sandbox actionSchema verified):
#   action 1 (打开/open)  -> 0xF2
#   action 2 (暂停/stop)  -> 0xF1
#   action 3 (关闭/close) -> 0xF0
CURTAIN_VAL_CLOSE = 0xF0
CURTAIN_VAL_STOP = 0xF1
CURTAIN_VAL_OPEN = 0xF2


@dataclass
class DiscoveredTerminal:
    """Live physical terminal discovered dynamically from ThinkHome P9S."""

    tid: str
    hw_type: int | None = None
    fw_version: str | None = None
    physical_num: int = 0
    initial_on: bool = False
    switch_channels: list[int] = field(default_factory=list)
    dimmer_channels: list[int] = field(default_factory=list)
    rgbw_routes: list[int] = field(default_factory=list)
    ac_routes: list[int] = field(default_factory=list)
    floor_routes: list[int] = field(default_factory=list)
    fresh_air_routes: list[int] = field(default_factory=list)
    music_routes: list[int] = field(default_factory=list)
    curtain_routes: list[int] = field(default_factory=list)
    security_zones: list[int] = field(default_factory=list)
    f1_lock_routes: list[int] = field(default_factory=list)
    water_heater_routes: list[int] = field(default_factory=list)
    machinery_air_routes: list[int] = field(default_factory=list)
    families_seen: set[int] = field(default_factory=set)

    @property
    def profile(self) -> HardwareProfile | None:
        return HW_TYPE_CATALOG.get(self.hw_type) if self.hw_type is not None else None

    @property
    def product(self) -> str:
        prof = self.profile
        if prof is not None:
            return prof.product
        if self.hw_type is not None:
            return f"HW_0x{self.hw_type:04X}"
        return "UNKNOWN"

    @property
    def model(self) -> str:
        prof = self.profile
        if prof is not None:
            return prof.model
        if self.hw_type is not None:
            return f"ThinkHome 0x{self.hw_type:04X}"
        return "ThinkHome Device"

    @property
    def default_device_name(self) -> str:
        suffix = self.tid[-4:].upper()
        if self.hw_type == HW_TYPE_P9S:
            return f"{HW_TYPE_CATALOG[HW_TYPE_P9S].display_name} ({suffix})"
        if self.hw_type in (HW_TYPE_P8C, HW_TYPE_RELAY_8CH_A):
            return f"ThinkHome P8C 灯控 #{self.physical_num or 1} ({suffix})"
        if self.hw_type in BREAKER_HW_TYPES:
            tag = f"#{self.physical_num:02d}" if self.physical_num else f"({suffix})"
            return f"ThinkHome P9C 断路器 {tag} ({suffix})"
        if self.hw_type == HW_TYPE_P4DC:
            return f"ThinkHome P4DC 调光控制器 #{self.physical_num or 1} ({suffix})"
        if self.hw_type in DIMMER_HW_TYPES:
            return f"ThinkHome 调光控制器 #{self.physical_num or 1} ({suffix})"
        if self.hw_type == HW_TYPE_RGBW_2CH:
            return f"ThinkHome RGBW 彩光控制器 #{self.physical_num or 1} ({suffix})"
        if self.hw_type in (HW_TYPE_K8PRO, HW_TYPE_PANEL_16):
            return f"ThinkHome K8pro 环境面板 #{self.physical_num or 1} ({suffix})"
        if self.hw_type == HW_TYPE_ENV_SENSOR:
            return f"ThinkHome 8合1环境监测器 #{self.physical_num or 1} ({suffix})"
        if self.hw_type == HW_TYPE_SECURITY:
            return f"ThinkHome 安防模块 #{self.physical_num or 1} ({suffix})"
        if self.hw_type == HW_TYPE_P9X_KT:
            return f"ThinkHome 中央空调 ({suffix})"
        if self.hw_type == HW_TYPE_P9X_DN:
            return f"ThinkHome 中央地暖 ({suffix})"
        if self.hw_type == HW_TYPE_P9X_XF:
            return f"ThinkHome 中央新风 ({suffix})"
        if self.hw_type == HW_TYPE_P9X_YY:
            return f"ThinkHome 背景音乐 ({suffix})"
        if self.hw_type == HW_TYPE_P9X_CL:
            return f"ThinkHome 电动窗帘 ({suffix})"
        return f"ThinkHome {self.product} ({suffix})"
