"""Live dynamic Cover platform for P9X-CL Dooya motorized curtains (hw=0x0084, family 0x21).

Firmware-verified CMD 0x10 -> RS-485 encoding (FUN_08027214 & 0x08009480):
  - Open:         op=0x10, val=0xF2 (RS-485: 65 06 00 84 00 01 <route> 03 02 01 F2)
  - Stop:         op=0x10, val=0xF1 (RS-485: 65 06 00 84 00 01 <route> 03 02 01 F1)
  - Close:        op=0x10, val=0xF0 (RS-485: 65 06 00 84 00 01 <route> 03 02 01 F0)
  - Set position: op=0x10, val=0..100 (RS-485: 65 06 00 84 00 01 <route> 03 02 01 <pct>)
"""
from __future__ import annotations

from typing import Any

from homeassistant.components.cover import (
    ATTR_POSITION,
    ATTR_TILT_POSITION,
    CoverDeviceClass,
    CoverEntity,
    CoverEntityFeature,
)
from homeassistant.config_entries import ConfigEntry
from homeassistant.core import HomeAssistant
from homeassistant.exceptions import HomeAssistantError
from homeassistant.helpers.entity_platform import AddEntitiesCallback
from homeassistant.helpers.restore_state import RestoreEntity

from . import ThinkHomeRuntime, get_runtime
from .const import (
    FAM_CURTAIN,
    CURTAIN_VAL_CLOSE,
    CURTAIN_VAL_OPEN,
    CURTAIN_VAL_STOP,
    HW_TYPE_P9X_CL,
)
from .entity import ThinkHomeEntity
from .protocol import CurtainState


class DynamicCoverManager:
    """Hot-adds motorized curtain entities when P9X-CL (0x0084) is discovered or reports family 0x21."""

    def __init__(
        self,
        runtime: ThinkHomeRuntime,
        async_add_entities: AddEntitiesCallback,
    ) -> None:
        self._runtime = runtime
        self._async_add_entities = async_add_entities
        self._created: set[tuple[str, int]] = set()
        self._seeded: set[str] = set()

    def sync_live_entities(self) -> list[ThinkHomeCurtain]:
        new_entities: list[ThinkHomeCurtain] = []
        st = self._runtime.client.state

        # Seed default dual tracks (1, 2) once P9X-CL (0x0084) is discovered
        for tid, term in list(self._runtime.terminals.items()):
            if term.hw_type == HW_TYPE_P9X_CL and tid not in self._seeded:
                self._seeded.add(tid)
                for route in (1, 2):
                    if (tid, route) not in self._created:
                        self._created.add((tid, route))
                        new_entities.append(ThinkHomeCurtain(self._runtime, tid, route))

        for tid, route in list(st.curtains.keys()):
            if (tid, route) not in self._created:
                self._created.add((tid, route))
                new_entities.append(ThinkHomeCurtain(self._runtime, tid, route))

        if new_entities:
            self._async_add_entities(new_entities)
        return new_entities


async def async_setup_entry(
    hass: HomeAssistant,
    entry: ConfigEntry,
    async_add_entities: AddEntitiesCallback,
) -> None:
    runtime = get_runtime(hass, entry)
    manager = DynamicCoverManager(runtime, async_add_entities)
    unsub = runtime.client.add_listener(manager.sync_live_entities)
    entry.async_on_unload(unsub)
    manager.sync_live_entities()


class ThinkHomeCurtain(ThinkHomeEntity, RestoreEntity, CoverEntity):
    """Motorized curtain track controlled via P9X-CL (family 0x21)."""

    _attr_device_class = CoverDeviceClass.CURTAIN
    _attr_supported_features = (
        CoverEntityFeature.OPEN
        | CoverEntityFeature.CLOSE
        | CoverEntityFeature.STOP
        | CoverEntityFeature.SET_POSITION
        | CoverEntityFeature.SET_TILT_POSITION
    )

    def __init__(
        self,
        runtime: ThinkHomeRuntime,
        tid: str,
        route: int,
        name: str | None = None,
    ) -> None:
        super().__init__(runtime, tid, f"curtain_route_{route}")
        self._route = route
        self._attr_name = name or f"电动窗帘 #{route}"

    def _curtain(self) -> CurtainState | None:
        return self._client.state.curtains.get((self._tid, self._route))

    async def async_added_to_hass(self) -> None:
        await super().async_added_to_hass()
        last = await self.async_get_last_state()
        if last is None:
            return
        curtain = self._client.state.curtains.setdefault((self._tid, self._route), CurtainState())
        attrs = last.attributes or {}
        if curtain.position is None and attrs.get("current_position") is not None:
            try:
                curtain.position = int(attrs["current_position"])
            except (TypeError, ValueError):
                pass

    def _ensure_write_allowed(self) -> None:
        if not self._runtime.write_allowed:
            raise HomeAssistantError("当前处于全局只读模式，请在集成「配置」中关闭只读模式后再操作。")

    @property
    def current_cover_position(self) -> int | None:
        c = self._curtain()
        return c.position if c else None

    @property
    def current_cover_tilt_position(self) -> int | None:
        c = self._curtain()
        return c.tilt if c else None

    @property
    def is_closed(self) -> bool | None:
        c = self._curtain()
        if c is None or c.position is None:
            return None
        return c.position == 0

    @property
    def is_opening(self) -> bool | None:
        c = self._curtain()
        if c is None or c.moving is None:
            return None
        return bool(c.moving and c.raw_action == CURTAIN_VAL_OPEN)

    @property
    def is_closing(self) -> bool | None:
        c = self._curtain()
        if c is None or c.moving is None:
            return None
        return bool(c.moving and c.raw_action == CURTAIN_VAL_CLOSE)

    @property
    def extra_state_attributes(self) -> dict[str, Any]:
        c = self._curtain()
        return {
            "terminal_id": self._tid,
            "route": self._route,
            "write_allowed": self._runtime.write_allowed,
            "tilt": c.tilt if c else None,
            "raw_action": c.raw_action if c else None,
            "legacy_state": c.legacy_state if c else None,
            "auxiliary": dict(c.auxiliary) if c else {},
            "settings": dict(self._client.state.resource_settings.get((self._tid, FAM_CURTAIN, self._route), {})),
            "online": c.online if c else None,
        }

    async def async_open_cover(self, **kwargs: Any) -> None:
        self._ensure_write_allowed()
        try:
            await self._client.async_set_curtain(self._tid, self._route, CURTAIN_VAL_OPEN)
        except ConnectionError as err:
            raise HomeAssistantError(f"打开 {self._attr_name} 失败：{err}") from err

    async def async_close_cover(self, **kwargs: Any) -> None:
        self._ensure_write_allowed()
        try:
            await self._client.async_set_curtain(self._tid, self._route, CURTAIN_VAL_CLOSE)
        except ConnectionError as err:
            raise HomeAssistantError(f"关闭 {self._attr_name} 失败：{err}") from err

    async def async_stop_cover(self, **kwargs: Any) -> None:
        self._ensure_write_allowed()
        try:
            await self._client.async_set_curtain(self._tid, self._route, CURTAIN_VAL_STOP)
        except ConnectionError as err:
            raise HomeAssistantError(f"停止 {self._attr_name} 失败：{err}") from err

    async def async_set_cover_position(self, **kwargs: Any) -> None:
        self._ensure_write_allowed()
        pos = kwargs.get(ATTR_POSITION)
        if pos is None:
            return
        pct = max(0, min(100, int(round(float(pos)))))
        try:
            await self._client.async_set_curtain(self._tid, self._route, pct)
        except ConnectionError as err:
            raise HomeAssistantError(f"设置 {self._attr_name} 位置失败：{err}") from err

    async def async_set_cover_tilt_position(self, **kwargs: Any) -> None:
        self._ensure_write_allowed()
        tilt = kwargs.get(ATTR_TILT_POSITION)
        if tilt is None:
            return
        pct = max(0, min(100, int(round(float(tilt)))))
        try:
            await self._client.async_set_curtain_tilt(self._tid, self._route, pct)
        except ConnectionError as err:
            raise HomeAssistantError(f"设置 {self._attr_name} 角度失败：{err}") from err
