"""Live dynamic Fan platform for P9X-XF central fresh air / ERV systems (family 0x17)."""
from __future__ import annotations

from typing import Any

from homeassistant.components.fan import FanEntity, FanEntityFeature
from homeassistant.config_entries import ConfigEntry
from homeassistant.core import HomeAssistant
from homeassistant.exceptions import HomeAssistantError
from homeassistant.helpers.entity_platform import AddEntitiesCallback

from . import ThinkHomeRuntime, get_runtime
from .const import FA_FAN_MAP, FA_MODE_MAP, HW_TYPE_P9X_XF, PRESET_TO_FA_MODE
from .entity import ThinkHomeEntity
from .protocol import (
    FA_OP_FAN,
    FA_OP_MODE,
    FA_OP_POWER,
    FreshAirState,
)


class DynamicFreshAirManager:
    """Hot-adds central fresh air / ERV entities when P9X-XF (0x0082) or family 0x17 reports."""

    def __init__(
        self,
        runtime: ThinkHomeRuntime,
        async_add_entities: AddEntitiesCallback,
    ) -> None:
        self._runtime = runtime
        self._async_add_entities = async_add_entities
        self._created: set[tuple[str, int]] = set()
        self._seeded: set[str] = set()

    def sync_live_entities(self) -> list[ThinkHomeFreshAir]:
        new_entities: list[ThinkHomeFreshAir] = []
        st = self._runtime.client.state

        for tid, term in list(self._runtime.terminals.items()):
            if term.hw_type == HW_TYPE_P9X_XF and tid not in self._seeded:
                self._seeded.add(tid)
                if (tid, 1) not in self._created:
                    self._created.add((tid, 1))
                    new_entities.append(ThinkHomeFreshAir(self._runtime, tid, 1))

        for tid, route in list(st.fresh_airs.keys()):
            if (tid, route) not in self._created:
                self._created.add((tid, route))
                new_entities.append(ThinkHomeFreshAir(self._runtime, tid, route))

        if new_entities:
            self._async_add_entities(new_entities)
        return new_entities


async def async_setup_entry(
    hass: HomeAssistant,
    entry: ConfigEntry,
    async_add_entities: AddEntitiesCallback,
) -> None:
    runtime = get_runtime(hass, entry)
    manager = DynamicFreshAirManager(runtime, async_add_entities)
    unsub = runtime.client.add_listener(manager.sync_live_entities)
    entry.async_on_unload(unsub)
    manager.sync_live_entities()


class ThinkHomeFreshAir(ThinkHomeEntity, FanEntity):
    """Central Fresh Air / ERV zone (P9X-XF, family 0x17)."""

    _attr_preset_modes = list(FA_MODE_MAP.values())
    _attr_speed_count = 3  # low=33%, medium=66%, high=100%
    _attr_supported_features = (
        FanEntityFeature.SET_SPEED
        | FanEntityFeature.PRESET_MODE
        | getattr(FanEntityFeature, "TURN_ON", 0)
        | getattr(FanEntityFeature, "TURN_OFF", 0)
    )

    def __init__(self, runtime: ThinkHomeRuntime, tid: str, route: int) -> None:
        super().__init__(runtime, tid, f"fa_route_{route}")
        self._route = route
        self._attr_name = f"中央新风 #{route}"

    @property
    def available(self) -> bool:
        state = self._fa()
        return super().available and state is not None and state.online is not False

    def _fa(self) -> FreshAirState | None:
        return self._client.state.fresh_airs.get((self._tid, self._route))

    def _ensure_write_allowed(self) -> None:
        if not self._runtime.write_allowed:
            raise HomeAssistantError("当前处于全局只读模式，请在集成「配置」中关闭只读模式后再操作。")

    @property
    def is_on(self) -> bool | None:
        fa = self._fa()
        return fa.power_on if fa else None

    @property
    def percentage(self) -> int | None:
        fa = self._fa()
        if fa is None:
            return None
        if fa.power_on is False:
            return 0
        if fa.fan_speed is None:
            return None
        # Application/Translator: 1=high, 2=medium, 3=low, 4=stop, 5=auto.
        return {1: 100, 2: 66, 3: 33, 4: 0, 5: 100}.get(fa.fan_speed, None)

    @property
    def preset_mode(self) -> str | None:
        fa = self._fa()
        if fa is None or fa.mode is None:
            return None
        return FA_MODE_MAP.get(fa.mode)

    @property
    def extra_state_attributes(self) -> dict[str, Any]:
        fa = self._fa()
        return {
            "terminal_id": self._tid,
            "route": self._route,
            "write_allowed": self._runtime.write_allowed,
            "fan_level": FA_FAN_MAP.get(fa.fan_speed, None) if fa and fa.fan_speed is not None else None,
            "raw_fan_speed": fa.fan_speed if fa else None,
            "exhaust_fan_speed": fa.exhaust_fan_speed if fa else None,
            "exhaust_fan_level": FA_FAN_MAP.get(fa.exhaust_fan_speed) if fa and fa.exhaust_fan_speed is not None else None,
            "bypass": fa.bypass if fa else None,
            "aux_heat": fa.aux_heat if fa else None,
            "assist_warm": fa.assist_warm if fa else None,
            "arefaction": fa.arefaction if fa else None,
            "target_temp_c": fa.target_temp_c if fa else None,
            "target_hum": fa.target_hum if fa else None,
            "pm25": fa.pm25 if fa else None,
            "voc": fa.voc if fa else None,
            "room_temp_c": fa.room_temp_c if fa else None,
            "outdoor_temp_c": fa.outdoor_temp_c if fa else None,
            "humidity_pct": fa.humidity_pct if fa else None,
            "outdoor_humidity_pct": fa.outdoor_humidity_pct if fa else None,
            "filter_status": fa.filter_status if fa else None,
            "fault_status": fa.fault_status if fa else None,
            "fault_code": fa.fault_code if fa else None,
            "panel_lock": fa.panel_lock if fa else None,
        }

    async def async_turn_on(
        self,
        percentage: int | None = None,
        preset_mode: str | None = None,
        **kwargs: Any,
    ) -> None:
        self._ensure_write_allowed()
        try:
            await self._client.async_set_fresh_air(self._tid, self._route, FA_OP_POWER, 1, wait_ack=False)
            if preset_mode is not None:
                await self.async_set_preset_mode(preset_mode)
            if percentage is not None:
                await self.async_set_percentage(percentage)
        except ConnectionError as err:
            raise HomeAssistantError(f"开启 {self._attr_name} 失败：{err}") from err

    async def async_turn_off(self, **kwargs: Any) -> None:
        self._ensure_write_allowed()
        try:
            await self._client.async_set_fresh_air(self._tid, self._route, FA_OP_POWER, 0, wait_ack=False)
        except ConnectionError as err:
            raise HomeAssistantError(f"关闭 {self._attr_name} 失败：{err}") from err

    async def async_set_percentage(self, percentage: int) -> None:
        self._ensure_write_allowed()
        try:
            if percentage <= 0:
                await self._client.async_set_fresh_air(self._tid, self._route, FA_OP_POWER, 0, wait_ack=False)
                return
            # 1=high, 2=medium, 3=low. 100% must select high, never stop (4).
            level = 3 if percentage <= 33 else 2 if percentage <= 66 else 1
            await self._client.async_set_fresh_air(self._tid, self._route, FA_OP_FAN, level, wait_ack=False)
        except ConnectionError as err:
            raise HomeAssistantError(f"设定 {self._attr_name} 风速失败：{err}") from err

    async def async_set_preset_mode(self, preset_mode: str) -> None:
        self._ensure_write_allowed()
        mode_val = PRESET_TO_FA_MODE.get(preset_mode)
        if mode_val is None:
            raise HomeAssistantError(f"不支持的新风模式：{preset_mode}")
        try:
            await self._client.async_set_fresh_air(self._tid, self._route, FA_OP_MODE, mode_val, wait_ack=False)
        except ConnectionError as err:
            raise HomeAssistantError(f"设定 {self._attr_name} 模式失败：{err}") from err
