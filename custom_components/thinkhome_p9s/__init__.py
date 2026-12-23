"""ThinkHome P9S Local Home Assistant integration (universal + K8pro binding edition)."""
from __future__ import annotations

from dataclasses import dataclass
from datetime import datetime
import logging
from typing import Any

from homeassistant.config_entries import ConfigEntry
from homeassistant.const import CONF_HOST, CONF_PORT, EVENT_HOMEASSISTANT_STOP
from homeassistant.core import Event, HomeAssistant
from homeassistant.exceptions import HomeAssistantError
from homeassistant.util import dt as dt_util

try:
    from homeassistant.helpers.storage import Store
except ImportError:  # pragma: no cover - lightweight offline unit test stubs
    Store = None  # type: ignore[assignment,misc]

from .client import P9SClient
from .const import (
    CONF_AC_SCAN_ONCE,
    CONF_SHORT_ACK_COORD,
    CONF_COORD_ID,
    CONF_READ_ONLY,
    CONF_RESCAN_NOW,
    DEFAULT_PORT,
    DOMAIN,
    DiscoveredTerminal,
    EVENT_PANEL_BUTTON_PRESS,
    FAM_CURTAIN,
    FAM_KEYPAD_10,
    NAME_TO_PANEL_CLIMATE_TYPE,
    NAME_TO_PANEL_CURTAIN_ACTION,
    NAME_TO_PANEL_GESTURE,
    NAME_TO_PANEL_NIGHT_MODE,
    NAME_TO_PANEL_TARGET_TYPE,
    PANEL_CLIMATE_TYPE_MAP,
    PANEL_CURTAIN_ACTION_MAP,
    PANEL_CURTAIN_ACTION_OPEN,
    PANEL_GESTURE_MAP,
    PANEL_GESTURE_SINGLE,
    PANEL_ITEM_POWER,
    PANEL_ITEM_TEMP,
    PANEL_ITEM_TIME,
    PANEL_NIGHT_MODE_MAP,
    PANEL_OP_BG_COLOR,
    PANEL_OP_IND_COLOR,
    PANEL_TARGET_TYPE_MAP,
    PLATFORMS,
    STORAGE_KEY_BINDINGS,
    STORAGE_VERSION_BINDINGS,
)
from .protocol import SEC_CFG_OP_B2

_LOGGER = logging.getLogger(__name__)

_SERVICES_REGISTERED_KEY = "_services_registered"


@dataclass
class ThinkHomeRuntime:
    client: P9SClient
    coord_id: str
    read_only: bool = False
    bindings_store: Any = None

    @property
    def terminals(self) -> dict[str, DiscoveredTerminal]:
        """Live terminals discovered dynamically from P9S (never statically locked)."""
        return self.client.state.discovered_terminals

    @property
    def write_allowed(self) -> bool:
        return not self.read_only

    async def async_save_panel_bindings(self) -> None:
        if self.bindings_store is None:
            return
        try:
            await self.bindings_store.async_save(self.client.state.export_panel_bindings())
        except Exception as err:  # noqa: BLE001
            _LOGGER.warning("Failed persisting ThinkHome panel bindings: %s", err)


def _resolve_runtime_for_tid(hass: HomeAssistant, tid: str) -> ThinkHomeRuntime:
    entries: dict[str, Any] = hass.data.get(DOMAIN, {})
    runtimes = [v for k, v in entries.items() if isinstance(v, ThinkHomeRuntime)]
    if not runtimes:
        raise HomeAssistantError("未找到运行中的 ThinkHome P9S 网关实例。")
    tid_up = tid.replace(" ", "").replace(":", "").replace("-", "").upper()
    for rt in runtimes:
        if tid_up in rt.terminals:
            return rt
    return runtimes[0]


def _ensure_services_registered(hass: HomeAssistant) -> None:
    domain_data = hass.data.setdefault(DOMAIN, {})
    if domain_data.get(_SERVICES_REGISTERED_KEY) or not hasattr(hass, "services"):
        return
    domain_data[_SERVICES_REGISTERED_KEY] = True

    async def _handle_send_raw(call: Any) -> None:
        d = call.data
        tid = str(d["tid"])
        rt = _resolve_runtime_for_tid(hass, tid)
        if not rt.write_allowed:
            raise HomeAssistantError("当前处于全局只读模式，禁止下发原始写指令。")
        await rt.client.async_send_raw(
            tid,
            int(d["family"]),
            int(d.get("route", 1)),
            sel=int(d.get("sel", 0x10)),
            d18=int(d.get("d18", 0)),
            d19=int(d.get("d19", 0)),
            d20=int(d.get("d20", 0)),
            d21=int(d.get("d21", 0)),
        )

    async def _handle_trigger_scene(call: Any) -> None:
        d = call.data
        tid = str(d["tid"])
        rt = _resolve_runtime_for_tid(hass, tid)
        if not rt.write_allowed:
            raise HomeAssistantError("当前处于全局只读模式，禁止触发面板场景。")
        await rt.client.async_trigger_keypad_scene(
            tid,
            int(d.get("family", FAM_KEYPAD_10)),
            int(d.get("channel", 1)),
            int(d.get("op", 1)),
            int(d.get("param", 0)),
        )

    async def _handle_security_arm(call: Any) -> None:
        d = call.data
        tid = str(d["tid"])
        rt = _resolve_runtime_for_tid(hass, tid)
        if not rt.write_allowed:
            raise HomeAssistantError("当前处于全局只读模式，禁止修改安防布撤防。")
        await rt.client.async_set_security_cfg(
            tid,
            int(d.get("zone", 1)),
            1 if bool(d["armed"]) else 0,
            op=SEC_CFG_OP_B2,
        )

    async def _handle_query_device(call: Any) -> None:
        d = call.data
        tid = str(d["tid"])
        rt = _resolve_runtime_for_tid(hass, tid)
        await rt.client.async_query_device(
            tid,
            int(d.get("family", FAM_CURTAIN)),
            int(d.get("route", 1)),
            int(d.get("op", 0)),
        )

    async def _handle_sync_time(call: Any) -> None:
        d = call.data
        entries: dict[str, Any] = hass.data.get(DOMAIN, {})
        runtimes = [v for v in entries.values() if isinstance(v, ThinkHomeRuntime)]
        if not runtimes:
            raise HomeAssistantError("未找到运行中的 ThinkHome P9S 网关实例。")
        target = str(d.get("coord_id") or "").strip()
        target_cid = target.replace(" ", "").replace(":", "").replace("-", "").upper()
        dt_val: datetime | None = None
        if d.get("datetime"):
            try:
                dt_val = datetime.fromisoformat(str(d["datetime"]))
            except ValueError as err:
                raise HomeAssistantError("请提供 ISO 格式的校时时间") from err
        matched = [
            rt for rt in runtimes if not target or rt.coord_id.upper() == target_cid
        ]
        if not matched:
            raise HomeAssistantError("未找到指定的 ThinkHome 网关，未发送校时指令。")
        if any(not rt.write_allowed for rt in matched):
            raise HomeAssistantError("目标网关中有只读设备，未发送校时指令。请指定可写的网关。")
        for rt in matched:
            try:
                await rt.client.async_sync_time(dt_val, source="service")
            except (OSError, ValueError) as err:
                raise HomeAssistantError(f"发送网关校时指令失败：{err}") from err

    async def _handle_set_panel_display(call: Any) -> None:
        d = call.data
        tid = str(d["tid"])
        rt = _resolve_runtime_for_tid(hass, tid)
        if not rt.write_allowed:
            raise HomeAssistantError("当前处于全局只读模式，禁止修改面板显示规则。")
        for key, item in (
            ("show_time", PANEL_ITEM_TIME),
            ("show_temp", PANEL_ITEM_TEMP),
            ("show_power", PANEL_ITEM_POWER),
        ):
            if key in d and d[key] is not None:
                try:
                    await rt.client.async_set_panel_show_item(tid, item, bool(d[key]), wait_ack=True)
                except (OSError, ValueError) as err:
                    raise HomeAssistantError(f"设置面板显示失败：{err}") from err

    async def _handle_set_panel_light(call: Any) -> None:
        d = call.data
        entries: dict[str, Any] = hass.data.get(DOMAIN, {})
        runtimes = [v for v in entries.values() if isinstance(v, ThinkHomeRuntime)]
        if not runtimes:
            raise HomeAssistantError("未找到运行中的 ThinkHome P9S 网关实例。")
        target_cid = str(d.get("coord_id") or "").replace(" ", "").replace(":", "").replace("-", "").upper()
        rt = next((r for r in runtimes if target_cid and r.coord_id.upper() == target_cid), runtimes[0])
        if not rt.write_allowed:
            raise HomeAssistantError("当前处于全局只读模式，禁止修改面板灯光与夜间显示规则。")
        if "night_mode" in d and d["night_mode"] is not None:
            raw_mode = d["night_mode"]
            if isinstance(raw_mode, int):
                mode = raw_mode
            elif str(raw_mode).isdigit():
                mode = int(str(raw_mode))
            else:
                mode = NAME_TO_PANEL_NIGHT_MODE.get(str(raw_mode), -1)
            if mode not in PANEL_NIGHT_MODE_MAP:
                raise HomeAssistantError(f"不支持的夜间显示模式：{raw_mode}")
            await rt.client.async_set_panel_night_mode(mode, wait_ack=False)
        for key, op in (("bg_rgb", PANEL_OP_BG_COLOR), ("ind_rgb", PANEL_OP_IND_COLOR)):
            rgb = d.get(key)
            if rgb is not None:
                if not isinstance(rgb, (list, tuple)) or len(rgb) != 3:
                    raise HomeAssistantError(f"{key} 必须是包含 3 个 0..255 整数的 RGB 列表")
                await rt.client.async_set_panel_color(
                    op, int(rgb[0]), int(rgb[1]), int(rgb[2]), wait_ack=False
                )

    def _parse_enum(raw: Any, name_map: dict[str, int], valid_map: dict[int, Any], label: str) -> int:
        if isinstance(raw, int):
            val = raw
        elif isinstance(raw, str):
            s = raw.strip()
            if s.lower().startswith("0x"):
                val = int(s, 16)
            elif s.isdigit():
                val = int(s)
            else:
                val = name_map.get(s.lower(), name_map.get(s, -1))
        else:
            val = -1
        if val not in valid_map:
            raise HomeAssistantError(f"不支持的 {label}：{raw}")
        return val

    def _resolve_runtime_for_coord(coord_id_opt: Any, tid_opt: Any = None) -> ThinkHomeRuntime:
        if tid_opt:
            return _resolve_runtime_for_tid(hass, str(tid_opt))
        entries: dict[str, Any] = hass.data.get(DOMAIN, {})
        runtimes = [v for v in entries.values() if isinstance(v, ThinkHomeRuntime)]
        if not runtimes:
            raise HomeAssistantError("未找到运行中的 ThinkHome P9S 网关实例。")
        target_cid = str(coord_id_opt or "").replace(" ", "").replace(":", "").replace("-", "").upper()
        return next((r for r in runtimes if target_cid and r.coord_id.upper() == target_cid), runtimes[0])

    async def _handle_bind_panel_key(call: Any) -> None:
        d = call.data
        panel_tid = str(d["panel_tid"]).replace(" ", "").replace(":", "").replace("-", "").upper()
        rt = _resolve_runtime_for_tid(hass, panel_tid)
        if not rt.write_allowed:
            raise HomeAssistantError("当前处于全局只读模式，禁止修改面板按键绑定。")
        key_num = int(d["key_num"])
        target_type = _parse_enum(
            d.get("target_type", "switch"),
            NAME_TO_PANEL_TARGET_TYPE,
            PANEL_TARGET_TYPE_MAP,
            "target_type",
        )
        gesture = _parse_enum(
            d.get("gesture", PANEL_GESTURE_SINGLE),
            NAME_TO_PANEL_GESTURE,
            PANEL_GESTURE_MAP,
            "gesture",
        )
        curtain_action = _parse_enum(
            d.get("curtain_action", PANEL_CURTAIN_ACTION_OPEN),
            NAME_TO_PANEL_CURTAIN_ACTION,
            PANEL_CURTAIN_ACTION_MAP,
            "curtain_action",
        )
        raw_gch = d.get("global_ch")
        try:
            await rt.client.async_bind_panel_key(
                panel_tid,
                key_num,
                target_type,
                target_tid=str(d.get("target_tid") or ""),
                channel=int(d.get("channel", 1)),
                global_ch=int(raw_gch) if raw_gch is not None and str(raw_gch) != "" else None,
                route=int(d.get("route", 1)),
                curtain_action=curtain_action,
                scene_id=int(d.get("scene_id", 1)),
                gesture=gesture,
                label=str(d.get("label") or ""),
                wait_ack=bool(d.get("wait_ack", True)),
            )
        except ValueError as err:
            raise HomeAssistantError(str(err)) from err
        await rt.async_save_panel_bindings()

    async def _handle_unbind_panel_key(call: Any) -> None:
        d = call.data
        panel_tid = str(d["panel_tid"]).replace(" ", "").replace(":", "").replace("-", "").upper()
        rt = _resolve_runtime_for_tid(hass, panel_tid)
        if not rt.write_allowed:
            raise HomeAssistantError("当前处于全局只读模式，禁止解绑面板按键。")
        gesture = _parse_enum(
            d.get("gesture", PANEL_GESTURE_SINGLE),
            NAME_TO_PANEL_GESTURE,
            PANEL_GESTURE_MAP,
            "gesture",
        )
        await rt.client.async_unbind_panel_key(
            panel_tid,
            int(d["key_num"]),
            gesture=gesture,
            wait_ack=bool(d.get("wait_ack", True)),
        )
        await rt.async_save_panel_bindings()

    async def _handle_start_panel_key_learning(call: Any) -> None:
        d = call.data
        target_tid = str(d.get("target_tid") or "").replace(" ", "").replace(":", "").replace("-", "").upper()
        rt = _resolve_runtime_for_coord(d.get("coord_id"), target_tid or None)
        if not rt.write_allowed:
            raise HomeAssistantError("当前处于全局只读模式，禁止进入按键学习模式。")
        target_type = _parse_enum(
            d.get("target_type", "switch"),
            NAME_TO_PANEL_TARGET_TYPE,
            PANEL_TARGET_TYPE_MAP,
            "target_type",
        )
        curtain_action = _parse_enum(
            d.get("curtain_action", PANEL_CURTAIN_ACTION_OPEN),
            NAME_TO_PANEL_CURTAIN_ACTION,
            PANEL_CURTAIN_ACTION_MAP,
            "curtain_action",
        )
        try:
            await rt.client.async_start_panel_key_learning(
                target_type,
                target_tid=target_tid,
                channel=int(d.get("channel", 1)),
                route=int(d.get("route", 1)),
                curtain_action=curtain_action,
                scene_id=int(d.get("scene_id", 1)),
                label=str(d.get("label") or ""),
            )
        except (ValueError, ConnectionError) as err:
            raise HomeAssistantError(str(err)) from err

    async def _handle_cancel_panel_key_learning(call: Any) -> None:
        d = call.data
        rt = _resolve_runtime_for_coord(d.get("coord_id"))
        if not rt.write_allowed:
            raise HomeAssistantError("当前处于全局只读模式，禁止操作按键学习模式。")
        await rt.client.async_cancel_panel_key_learning(wait_ack=bool(d.get("wait_ack", True)))

    async def _handle_set_panel_key_led(call: Any) -> None:
        d = call.data
        panel_tid = str(d["panel_tid"]).replace(" ", "").replace(":", "").replace("-", "").upper()
        rt = _resolve_runtime_for_tid(hass, panel_tid)
        if not rt.write_allowed:
            raise HomeAssistantError("当前处于全局只读模式，禁止控制面板按键指示灯。")
        await rt.client.async_set_panel_key_led(
            panel_tid,
            int(d["key_num"]),
            bool(d.get("on", True)),
            wait_ack=bool(d.get("wait_ack", True)),
        )

    async def _handle_bind_panel_climate(call: Any) -> None:
        d = call.data
        panel_tid = str(d["panel_tid"]).replace(" ", "").replace(":", "").replace("-", "").upper()
        rt = _resolve_runtime_for_tid(hass, panel_tid)
        if not rt.write_allowed:
            raise HomeAssistantError("当前处于全局只读模式，禁止修改面板温控绑定。")
        climate_type = _parse_enum(
            d.get("climate_type", "ac"),
            NAME_TO_PANEL_CLIMATE_TYPE,
            PANEL_CLIMATE_TYPE_MAP,
            "climate_type",
        )
        target_tid = str(d["target_tid"]).replace(" ", "").replace(":", "").replace("-", "").upper()
        try:
            await rt.client.async_bind_panel_climate(
                panel_tid,
                climate_type,
                target_tid,
                route=int(d.get("route", 1)),
                bind=bool(d.get("bind", True)),
                wait_ack=bool(d.get("wait_ack", True)),
            )
        except ValueError as err:
            raise HomeAssistantError(str(err)) from err
        await rt.async_save_panel_bindings()

    hass.services.async_register(DOMAIN, "send_raw_command", _handle_send_raw)
    hass.services.async_register(DOMAIN, "trigger_keypad_scene", _handle_trigger_scene)
    hass.services.async_register(DOMAIN, "set_security_arm", _handle_security_arm)
    hass.services.async_register(DOMAIN, "query_device", _handle_query_device)
    hass.services.async_register(DOMAIN, "sync_time", _handle_sync_time)
    hass.services.async_register(DOMAIN, "set_panel_display", _handle_set_panel_display)
    hass.services.async_register(DOMAIN, "set_panel_light", _handle_set_panel_light)
    hass.services.async_register(DOMAIN, "bind_panel_key", _handle_bind_panel_key)
    hass.services.async_register(DOMAIN, "unbind_panel_key", _handle_unbind_panel_key)
    hass.services.async_register(DOMAIN, "start_panel_key_learning", _handle_start_panel_key_learning)
    hass.services.async_register(DOMAIN, "cancel_panel_key_learning", _handle_cancel_panel_key_learning)
    hass.services.async_register(DOMAIN, "set_panel_key_led", _handle_set_panel_key_led)
    hass.services.async_register(DOMAIN, "bind_panel_climate", _handle_bind_panel_climate)


async def async_setup_entry(hass: HomeAssistant, entry: ConfigEntry) -> bool:
    """Set up ThinkHome P9S Local with live dynamic device discovery from P9S."""
    host: str = entry.data[CONF_HOST]
    port: int = int(entry.data.get(CONF_PORT, DEFAULT_PORT))
    coord_id: str = str(entry.data.get(CONF_COORD_ID) or "").upper()
    read_only: bool = bool(entry.options.get(CONF_READ_ONLY, False))

    def _on_host_changed(new_host: str) -> None:
        if entry.data.get(CONF_HOST) != new_host:
            _LOGGER.info(
                "Persisting updated DHCP IP for ThinkHome P9S (%s): %s -> %s",
                coord_id,
                entry.data.get(CONF_HOST),
                new_host,
            )
            hass.config_entries.async_update_entry(
                entry,
                data={**entry.data, CONF_HOST: new_host},
                title=(
                    f"ThinkHome P9S ({new_host} · {coord_id[-4:]})"
                    if coord_id
                    else f"ThinkHome P9S ({new_host})"
                ),
            )

    client = P9SClient(
        host=host,
        port=port,
        expected_coord_id=coord_id or None,
        on_host_changed=_on_host_changed,
        learned_short_heartbeat=bool(coord_id and entry.data.get(CONF_SHORT_ACK_COORD) == coord_id),
        control_allowed=lambda: not entry.options.get(CONF_READ_ONLY, False),
        local_now=dt_util.now,
    )
    if coord_id:
        client.state.coord_id = coord_id

    bindings_store = None
    if Store is not None:
        bindings_store = Store(
            hass,
            STORAGE_VERSION_BINDINGS,
            f"{STORAGE_KEY_BINDINGS}.{entry.entry_id}",
        )
        try:
            saved_bindings = await bindings_store.async_load()
            client.state.load_panel_bindings(saved_bindings)
        except Exception as err:  # noqa: BLE001
            _LOGGER.warning("Failed loading ThinkHome panel bindings: %s", err)

    await client.start()

    runtime = ThinkHomeRuntime(
        client=client,
        coord_id=coord_id or host,
        read_only=read_only,
        bindings_store=bindings_store,
    )
    hass.data.setdefault(DOMAIN, {})[entry.entry_id] = runtime
    _ensure_services_registered(hass)

    def _on_p9s_event(ev: dict[str, Any]) -> None:
        ev_type = ev.get("type")
        if ev_type == "heartbeat_preference" and coord_id:
            # Store only a proven preference, bound to gateway identity, never its IP.
            data = dict(entry.data)
            if ev["short"]:
                data[CONF_SHORT_ACK_COORD] = coord_id
            else:
                data.pop(CONF_SHORT_ACK_COORD, None)
            if data != entry.data:
                hass.config_entries.async_update_entry(entry, data=data)
        elif ev_type == "panel_button_press":
            hass.bus.async_fire(
                EVENT_PANEL_BUTTON_PRESS,
                {
                    "entry_id": entry.entry_id,
                    "coord_id": runtime.coord_id,
                    "terminal_id": ev.get("tid"),
                    "key_num": ev.get("key_num"),
                    "gesture": ev.get("gesture"),
                    "gesture_name": ev.get("gesture_name"),
                },
            )
        elif ev_type in ("panel_key_bind", "panel_climate_bind") and bindings_store is not None:
            hass.async_create_task(runtime.async_save_panel_bindings())

    entry.async_on_unload(client.add_event_listener(_on_p9s_event))

    async def _on_hass_stop(_event: Event) -> None:
        await client.stop()

    entry.async_on_unload(
        hass.bus.async_listen_once(EVENT_HOMEASSISTANT_STOP, _on_hass_stop)
    )
    entry.async_on_unload(entry.add_update_listener(_async_update_listener))

    await hass.config_entries.async_forward_entry_setups(entry, PLATFORMS)
    return True


async def _async_update_listener(hass: HomeAssistant, entry: ConfigEntry) -> None:
    """Apply runtime options live, or trigger an immediate fresh P9S RS-485 sweep."""
    runtime: ThinkHomeRuntime | None = hass.data.get(DOMAIN, {}).get(entry.entry_id)
    if runtime is None:
        return

    runtime.read_only = bool(entry.options.get(CONF_READ_ONLY, False))
    ac_scan = bool(entry.options.get(CONF_AC_SCAN_ONCE, False))
    if ac_scan or entry.options.get(CONF_RESCAN_NOW, False):
        _LOGGER.info("Triggering immediate live P9S RS-485 re-scan for %s", runtime.client.host)
        hass.config_entries.async_update_entry(
            entry,
            options={**entry.options, CONF_RESCAN_NOW: False, CONF_AC_SCAN_ONCE: False},
        )
        await runtime.client.async_trigger_rescan(ac_scan=ac_scan)
    runtime.client._notify()  # noqa: SLF001


async def async_unload_entry(hass: HomeAssistant, entry: ConfigEntry) -> bool:
    """Unload a ThinkHome P9S config entry."""
    unload_ok = await hass.config_entries.async_unload_platforms(entry, PLATFORMS)
    runtime: ThinkHomeRuntime | None = hass.data.get(DOMAIN, {}).pop(entry.entry_id, None)
    if runtime is not None:
        await runtime.client.stop()
    return unload_ok


def get_runtime(hass: HomeAssistant, entry: ConfigEntry) -> ThinkHomeRuntime:
    """Helper to fetch runtime container for a config entry."""
    return hass.data[DOMAIN][entry.entry_id]
