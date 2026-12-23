"""Manual actions for the ThinkHome gateway and its terminals."""
from __future__ import annotations

from typing import Any

from homeassistant.components.button import ButtonEntity
from homeassistant.config_entries import ConfigEntry
from homeassistant.core import HomeAssistant
from homeassistant.exceptions import HomeAssistantError
from homeassistant.helpers.entity import EntityCategory
from homeassistant.helpers.entity_platform import AddEntitiesCallback

from . import ThinkHomeRuntime, get_runtime
from .const import DEFAULT_FLOOR_ROUTES, HW_TYPE_P9X_DN
from .entity import ThinkHomeEntity


async def async_setup_entry(
    hass: HomeAssistant,
    entry: ConfigEntry,
    async_add_entities: AddEntitiesCallback,
) -> None:
    runtime = get_runtime(hass, entry)
    async_add_entities([ThinkHomeSyncTimeButton(runtime)])
    floor_added: set[tuple[str, int]] = set()

    def add_buttons() -> None:
        new: list[ButtonEntity] = []
        for tid, term in runtime.terminals.items():
            if term.hw_type != HW_TYPE_P9X_DN:
                continue
            for route in (*DEFAULT_FLOOR_ROUTES, *term.floor_routes):
                if 1 <= route <= 64 and (tid, route) not in floor_added:
                    floor_added.add((tid, route))
                    new.append(ThinkHomeUnlockFloorPanelButton(runtime, tid, route))
        if new:
            async_add_entities(new)

    entry.async_on_unload(runtime.client.add_listener(add_buttons))
    add_buttons()


class ThinkHomeUnlockFloorPanelButton(ThinkHomeEntity, ButtonEntity):
    """Send the HaiLin 9026 panel unlock for one heating zone."""

    _attr_entity_category = EntityCategory.CONFIG
    _attr_icon = "mdi:lock-open-variant-outline"

    def __init__(self, runtime: ThinkHomeRuntime, tid: str, route: int) -> None:
        super().__init__(runtime, tid, f"floor_unlock_{route}")
        self._route = route
        self._attr_name = f"解锁地暖面板 #{route}"

    @property
    def available(self) -> bool:
        term = self._runtime.terminals.get(self._tid)
        return bool(self._client.state.ready and term and term.hw_type == HW_TYPE_P9X_DN)

    async def async_press(self) -> None:
        if not self._runtime.write_allowed:
            raise HomeAssistantError("当前为全局只读模式，未发送地暖面板解锁指令")
        if not self.available:
            raise HomeAssistantError("网关或地暖模块未就绪，未发送解锁指令")
        try:
            confirmed = await self._client.async_set_floor_panel_lock(self._tid, self._route, 0)
        except (OSError, ValueError) as err:
            raise HomeAssistantError(f"{self._attr_name} 失败，{err}") from err
        if not confirmed:
            raise HomeAssistantError(f"未收到地暖分区 #{self._route} 的解锁确认，请在墙上面板试调温度")


class ThinkHomeSyncTimeButton(ThinkHomeEntity, ButtonEntity):
    """Push Home Assistant's local time to P9S & K8pro wall panels via CMD 0x08 sub 3."""

    _attr_entity_category = EntityCategory.CONFIG
    _attr_icon = "mdi:clock-check-outline"

    def __init__(self, runtime: ThinkHomeRuntime) -> None:
        super().__init__(runtime, runtime.coord_id, "sync_time", is_gateway=True)
        self._attr_name = "同步面板时间"

    @property
    def extra_state_attributes(self) -> dict[str, Any]:
        st = self._client.state
        return {
            "coord_id": st.coord_id,
            "last_time_sync": st.last_time_sync_iso,
            "time_sync_count": st.time_sync_count,
            "gateway_time": st.gateway_time,
        }

    async def async_press(self) -> None:
        try:
            await self._client.async_sync_time()
        except (ConnectionError, TimeoutError, ValueError) as err:
            raise HomeAssistantError(f"同步 P9S/K8pro 面板时间失败：{err}") from err
