"""Live dynamic Climate platform for P9X-KT (central AC) and P9X-DN (floor heating).

Adapts automatically to any apartment layout in real time:
  - Hot-adds AC climate entities for every active (tid, route) reported via CMD 0x90 family 0x15.
  - Hot-adds floor heating entities when P9X-DN (0x0081) is discovered or reports family 0x16.
  - Full firmware-verified CMD 0x10 control (power, mode, fan speed, target temperature),
    gated by `runtime.write_allowed` (global read-only toggle in integration options).
"""
from __future__ import annotations

import asyncio
from typing import Any

from homeassistant.components.climate import (
    ClimateEntity,
    ClimateEntityFeature,
    HVACMode,
)
from homeassistant.config_entries import ConfigEntry
from homeassistant.const import ATTR_TEMPERATURE, UnitOfTemperature
from homeassistant.core import HomeAssistant
from homeassistant.exceptions import HomeAssistantError
from homeassistant.helpers import entity_registry as er
from homeassistant.helpers.entity_platform import AddEntitiesCallback
from homeassistant.helpers.restore_state import RestoreEntity

from . import ThinkHomeRuntime, get_runtime
from .const import (
    FAM_FLOOR_HEAT,
    AC_FAN_MAP,
    AC_MODE_MAP,
    AC_MODE_RAW_LABELS,
    AC_SWING_MAP,
    DEFAULT_FLOOR_ROUTES,
    PX_FAN_MAPS,
    HVAC_TO_AC_MODE,
    HW_TYPE_P9X_DN,
    SWING_TO_AC_WIND,
)
from .entity import ThinkHomeEntity
from .protocol import ClimateZoneState

_STR_TO_HVAC: dict[str, HVACMode] = {
    "off": HVACMode.OFF,
    "heat": HVACMode.HEAT,
    "cool": HVACMode.COOL,
    "fan_only": HVACMode.FAN_ONLY,
    "auto": HVACMode.AUTO,
    "dry": HVACMode.DRY,
}

# HA 2026.11+ renamed ClimateEntity temperature_unit/current_temperature/target_temperature
# to native_* and warns when legacy attributes are defined. Older HA cores (e.g. 2024.x / 2025.x)
# only read the legacy names and raise AttributeError if _attr_temperature_unit is absent.
_CLIMATE_USES_NATIVE_TEMP = hasattr(ClimateEntity, "native_temperature_unit")


class _ThinkHomeClimateBase(ThinkHomeEntity, RestoreEntity, ClimateEntity):
    """Cross-version HA ClimateEntity base (zero-warning on HA 2026.11+, full compat on HA < 2026.11)."""

    def _current_temp_c(self) -> float | None:
        raise NotImplementedError

    def _target_temp_c(self) -> float | None:
        raise NotImplementedError

    if _CLIMATE_USES_NATIVE_TEMP:
        _attr_native_temperature_unit = UnitOfTemperature.CELSIUS

        @property
        def native_current_temperature(self) -> float | None:
            return self._current_temp_c()

        @property
        def native_target_temperature(self) -> float | None:
            return self._target_temp_c()
    else:
        _attr_temperature_unit = UnitOfTemperature.CELSIUS

        @property
        def current_temperature(self) -> float | None:
            return self._current_temp_c()

        @property
        def target_temperature(self) -> float | None:
            return self._target_temp_c()


class DynamicClimateManager:
    """Tracks live AC & floor heating zones and hot-adds new routes dynamically."""

    def __init__(
        self,
        runtime: ThinkHomeRuntime,
        async_add_entities: AddEntitiesCallback,
    ) -> None:
        self._runtime = runtime
        self._async_add_entities = async_add_entities
        self._ac_created: set[tuple[str, int]] = set()
        self._floor_created: set[tuple[str, int]] = set()
        self._floor_seeded: set[str] = set()

    def sync_live_entities(self) -> list[ClimateEntity]:
        new_entities: list[ClimateEntity] = []
        st = self._runtime.client.state

        # Seed default routes 1..4 once a P9X-DN (0x0081) is discovered (passive-silent on cold start)
        for tid, term in list(self._runtime.terminals.items()):
            if term.hw_type == HW_TYPE_P9X_DN and tid not in self._floor_seeded:
                self._floor_seeded.add(tid)
                for route in DEFAULT_FLOOR_ROUTES:
                    if (tid, route) not in self._floor_created:
                        self._floor_created.add((tid, route))
                        new_entities.append(ThinkHomeFloorHeatZone(self._runtime, tid, route))

        # Only valid spontaneous reports and registry restoration add to this set.
        for tid, route in sorted(st.known_ac_routes - self._ac_created):
            self._ac_created.add((tid, route))
            new_entities.append(ThinkHomeACZone(self._runtime, tid, route))

        for tid, route in list(st.floor_zones.keys()):
            if (tid, route) not in self._floor_created:
                self._floor_created.add((tid, route))
                new_entities.append(ThinkHomeFloorHeatZone(self._runtime, tid, route))

        if new_entities:
            self._async_add_entities(new_entities)
        return new_entities


    def restore_known_ac_routes(self, routes: list[tuple[str, int]]) -> list[ClimateEntity]:
        """Restore previously discovered AC zones on HA restart so they are immediately available."""
        new_entities: list[ClimateEntity] = []
        for tid, route in routes:
            key = (tid.upper(), route)
            if key not in self._ac_created:
                self._ac_created.add(key)
                self._runtime.client.state.known_ac_routes.add(key)
                new_entities.append(ThinkHomeACZone(self._runtime, key[0], route))
        if new_entities:
            self._async_add_entities(new_entities)
        return new_entities


async def async_setup_entry(
    hass: HomeAssistant,
    entry: ConfigEntry,
    async_add_entities: AddEntitiesCallback,
) -> None:
    runtime = get_runtime(hass, entry)
    manager = DynamicClimateManager(runtime, async_add_entities)

    # Restore previously discovered AC routes from HA's Entity Registry so they are
    # immediately available (and exposed to HomeKit) right after restart without waiting
    # for slow VRV indoor-unit polling cycles.
    ent_reg = er.async_get(hass)
    known_ac_routes: list[tuple[str, int]] = []
    for reg_entry in er.async_entries_for_config_entry(ent_reg, entry.entry_id):
        uid = reg_entry.unique_id or ""
        if uid.startswith("thinkhome_p9s_") and "_ac_route_" in uid:
            rest = uid[len("thinkhome_p9s_") :]
            tid_part, _, route_part = rest.partition("_ac_route_")
            if len(tid_part) == 16 and route_part.isdigit():
                known_ac_routes.append((tid_part.upper(), int(route_part)))
    if known_ac_routes:
        manager.restore_known_ac_routes(known_ac_routes)

    unsub = runtime.client.add_listener(manager.sync_live_entities)
    entry.async_on_unload(unsub)
    manager.sync_live_entities()


class ThinkHomeACZone(_ThinkHomeClimateBase):
    """Central AC zone (P9X-KT, family 0x15) with firmware-verified CMD 0x10 control."""

    _attr_min_temp = 16.0
    _attr_max_temp = 32.0
    _attr_target_temperature_step = 1.0
    _attr_hvac_modes = [
        HVACMode.OFF,
        HVACMode.COOL,
        HVACMode.HEAT,
        HVACMode.FAN_ONLY,
        HVACMode.DRY,
        HVACMode.AUTO,
    ]
    _attr_swing_modes = list(AC_SWING_MAP.values())
    _attr_supported_features = (
        ClimateEntityFeature.TARGET_TEMPERATURE
        | ClimateEntityFeature.FAN_MODE
        | ClimateEntityFeature.SWING_MODE
        | getattr(ClimateEntityFeature, "TURN_ON", 0)
        | getattr(ClimateEntityFeature, "TURN_OFF", 0)
    )

    def __init__(
        self,
        runtime: ThinkHomeRuntime,
        tid: str,
        route: int,
        name: str | None = None,
    ) -> None:
        super().__init__(runtime, tid, f"ac_route_{route}")
        self._route = route
        self._attr_name = name or f"空调分区 #{route}"

    def _zone(self) -> ClimateZoneState | None:
        return self._client.state.ac_zones.get((self._tid, self._route))

    @property
    def available(self) -> bool:
        z = self._zone()
        return bool(super().available and (z is None or z.online is not False))

    async def async_added_to_hass(self) -> None:
        await super().async_added_to_hass()
        last = await self.async_get_last_state()
        if last is None:
            return
        zone = self._client.state.ac_zones.setdefault((self._tid, self._route), ClimateZoneState())
        attrs = last.attributes or {}
        if zone.room_temp_c is None and attrs.get("current_temperature") is not None:
            try:
                zone.room_temp_c = float(attrs["current_temperature"])
            except (TypeError, ValueError):
                pass
        if (
            zone.target_temp_c is None
            and attrs.get("temperature") is not None
            and attrs.get("target_temp_synced", True)
        ):
            try:
                zone.target_temp_c = float(attrs["temperature"])
            except (TypeError, ValueError):
                pass
        if zone.power_on is None and last.state not in (None, "unknown", "unavailable"):
            zone.power_on = last.state != HVACMode.OFF.value
            if zone.mode is None and last.state in HVAC_TO_AC_MODE:
                zone.mode = HVAC_TO_AC_MODE[last.state]
        if zone.fan_speed is None:
            raw = attrs.get("raw_fan_speed")
            zone.fan_speed = raw if isinstance(raw, int) else self._fan_value(attrs.get("fan_mode"))

    def _fan_map(self) -> dict[int, str]:
        profile = self._client.state.px_profiles.get(self._tid, {})
        return PX_FAN_MAPS.get(profile.get("product_class"), AC_FAN_MAP)

    def _fan_value(self, name: str | None) -> int | None:
        return next((v for v, label in self._fan_map().items() if label == name), None)

    @property
    def fan_modes(self) -> list[str]:
        return list(self._fan_map().values())

    def _ensure_write_allowed(self) -> None:
        if not self._runtime.write_allowed:
            raise HomeAssistantError("当前处于全局只读模式，请在集成「配置」中关闭只读模式后再操作。")

    def _current_temp_c(self) -> float | None:
        z = self._zone()
        return z.room_temp_c if z else None

    def _target_temp_c(self) -> float | None:
        z = self._zone()
        return z.target_temp_c if z else None

    @property
    def hvac_mode(self) -> HVACMode | None:
        z = self._zone()
        if z is None or z.power_on is None:
            return None
        if not z.power_on:
            return HVACMode.OFF
        mode_str = AC_MODE_MAP.get(z.mode or 0, "auto")
        return _STR_TO_HVAC.get(mode_str, HVACMode.AUTO)

    @property
    def fan_mode(self) -> str | None:
        z = self._zone()
        if z is None or z.fan_speed is None:
            return None
        return self._fan_map().get(z.fan_speed, str(z.fan_speed))

    @property
    def swing_mode(self) -> str | None:
        z = self._zone()
        if z is None or z.wind_dir is None:
            return None
        return AC_SWING_MAP.get(z.wind_dir, str(z.wind_dir))

    @property
    def extra_state_attributes(self) -> dict[str, Any]:
        z = self._zone()
        return {
            "terminal_id": self._tid,
            "route": self._route,
            "write_allowed": self._runtime.write_allowed,
            "online_flag": z.online if z else None,
            "raw_mode": z.mode if z else None,
            "raw_mode_label": AC_MODE_RAW_LABELS.get(z.mode) if z and z.mode is not None else None,
            "raw_fan_speed": z.fan_speed if z else None,
            "px_class": self._client.state.px_profiles.get(self._tid, {}).get("product_class"),
            "raw_wind_dir": z.wind_dir if z else None,
            "panel_lock": z.panel_lock if z else None,
            "raw_error_code": z.error_code if z else None,
            "fault_status": z.fault_status if z else None,
            "filter_status": z.filter_status if z else None,
            "compressor_on": z.compressor_on if z else None,
        }

    async def async_set_hvac_mode(self, hvac_mode: HVACMode) -> None:
        self._ensure_write_allowed()
        try:
            if hvac_mode == HVACMode.OFF:
                await self._client.async_set_ac_power(self._tid, self._route, False)
                return
            mode_val = HVAC_TO_AC_MODE.get(hvac_mode.value)
            if mode_val is None:
                raise HomeAssistantError(f"不支持的空调模式：{hvac_mode}")
            z = self._zone()
            if z is None or not z.power_on:
                await self._client.async_set_ac_power(self._tid, self._route, True)
                await asyncio.sleep(0.25)
            await self._client.async_set_ac_mode(self._tid, self._route, mode_val)
        except ConnectionError as err:
            raise HomeAssistantError(f"控制 {self._attr_name} 失败：{err}") from err

    async def async_turn_on(self) -> None:
        self._ensure_write_allowed()
        try:
            await self._client.async_set_ac_power(self._tid, self._route, True)
        except ConnectionError as err:
            raise HomeAssistantError(f"打开 {self._attr_name} 失败：{err}") from err

    async def async_turn_off(self) -> None:
        self._ensure_write_allowed()
        try:
            await self._client.async_set_ac_power(self._tid, self._route, False)
        except ConnectionError as err:
            raise HomeAssistantError(f"关闭 {self._attr_name} 失败：{err}") from err

    async def async_set_temperature(self, **kwargs: Any) -> None:
        self._ensure_write_allowed()
        temp = kwargs.get(ATTR_TEMPERATURE)
        hvac_mode = kwargs.get("hvac_mode")
        try:
            if hvac_mode is not None:
                await self.async_set_hvac_mode(HVACMode(hvac_mode))
            if temp is not None:
                await self._client.async_set_ac_temperature(self._tid, self._route, float(temp))
        except ConnectionError as err:
            raise HomeAssistantError(f"设定 {self._attr_name} 温度失败：{err}") from err

    async def async_set_panel_lock(self, lock_val: int) -> None:
        self._ensure_write_allowed()
        try:
            await self._client.async_set_ac_panel_lock(self._tid, self._route, lock_val)
        except (ConnectionError, ValueError) as err:
            raise HomeAssistantError(f"设定 {self._attr_name} 面板锁失败：{err}") from err

    async def async_set_fan_mode(self, fan_mode: str) -> None:
        self._ensure_write_allowed()
        fan_val = self._fan_value(fan_mode)
        if fan_val is None:
            raise HomeAssistantError(f"不支持的风速模式：{fan_mode}")
        try:
            await self._client.async_set_ac_fan(self._tid, self._route, fan_val)
        except ConnectionError as err:
            raise HomeAssistantError(f"设定 {self._attr_name} 风速失败：{err}") from err

    async def async_set_swing_mode(self, swing_mode: str) -> None:
        self._ensure_write_allowed()
        wind_val = SWING_TO_AC_WIND.get(swing_mode)
        if wind_val is None:
            raise HomeAssistantError(f"不支持的摆风模式：{swing_mode}")
        try:
            await self._client.async_set_ac_wind_dir(self._tid, self._route, wind_val)
        except ConnectionError as err:
            raise HomeAssistantError(f"设定 {self._attr_name} 风向失败：{err}") from err


class ThinkHomeFloorHeatZone(_ThinkHomeClimateBase):
    """Floor heating zone (P9X-DN, family 0x16) with firmware-verified CMD 0x10 control."""

    _attr_min_temp = 5.0
    _attr_max_temp = 35.0
    _attr_target_temperature_step = 0.5
    _attr_hvac_modes = [HVACMode.OFF, HVACMode.HEAT]
    _attr_supported_features = (
        ClimateEntityFeature.TARGET_TEMPERATURE
        | getattr(ClimateEntityFeature, "TURN_ON", 0)
        | getattr(ClimateEntityFeature, "TURN_OFF", 0)
    )

    def __init__(
        self,
        runtime: ThinkHomeRuntime,
        tid: str,
        route: int,
        name: str | None = None,
    ) -> None:
        super().__init__(runtime, tid, f"floor_route_{route}")
        self._route = route
        self._attr_name = name or f"地暖分区 #{route}"

    def _zone(self) -> ClimateZoneState | None:
        return self._client.state.floor_zones.get((self._tid, self._route))

    @property
    def available(self) -> bool:
        z = self._zone()
        return bool(super().available and (z is None or z.online is not False))

    async def async_added_to_hass(self) -> None:
        await super().async_added_to_hass()
        last = await self.async_get_last_state()
        if last is None:
            return
        zone = self._client.state.floor_zones.setdefault((self._tid, self._route), ClimateZoneState())
        attrs = last.attributes or {}
        if zone.room_temp_c is None and attrs.get("current_temperature") is not None:
            try:
                zone.room_temp_c = float(attrs["current_temperature"])
            except (TypeError, ValueError):
                pass
        if (
            zone.target_temp_c is None
            and attrs.get("temperature") is not None
            and attrs.get("target_temp_synced", True)
        ):
            try:
                zone.target_temp_c = float(attrs["temperature"])
            except (TypeError, ValueError):
                pass
        if zone.power_on is None and last.state in (HVACMode.OFF.value, HVACMode.HEAT.value):
            zone.power_on = last.state == HVACMode.HEAT.value

    def _ensure_write_allowed(self) -> None:
        if not self._runtime.write_allowed:
            raise HomeAssistantError("当前处于全局只读模式，请在集成「配置」中关闭只读模式后再操作。")

    def _current_temp_c(self) -> float | None:
        z = self._zone()
        return z.room_temp_c if z else None

    def _target_temp_c(self) -> float | None:
        z = self._zone()
        if z and z.target_temp_c is not None:
            return z.target_temp_c
        # P9X-DN only pushes target_temp when modified (not on cold start or power-on).
        # HA's Thermostat UI hides/disables the dial & +/- controls whenever temperature
        # is None, so provide an in-range UI seed until the first real temperature sync.
        if z and z.room_temp_c is not None:
            return float(max(self._attr_min_temp, min(self._attr_max_temp, round(z.room_temp_c))))
        return 22.0

    @property
    def hvac_mode(self) -> HVACMode | None:
        z = self._zone()
        if z is None or z.power_on is None:
            return None
        return HVACMode.HEAT if z.power_on else HVACMode.OFF

    @property
    def extra_state_attributes(self) -> dict[str, Any]:
        z = self._zone()
        return {
            "terminal_id": self._tid,
            "route": self._route,
            "write_allowed": self._runtime.write_allowed,
            "target_temp_synced": bool(z and z.target_temp_c is not None),
            "raw_mode": z.mode if z else None,
            "valve_on": z.valve_on if z else None,
            "settings": dict(self._client.state.resource_settings.get((self._tid, FAM_FLOOR_HEAT, self._route), {})),
            "panel_lock": z.panel_lock if z else None,
            "online": z.online if z else None,
            "fault_status": z.fault_status if z else None,
            "fault_code": z.error_code if z else None,
            "note": "地暖从机仅在状态变化或下发控制时上报增量帧，首次调温后自动同步并持久记住设定温度。",
        }

    async def async_set_hvac_mode(self, hvac_mode: HVACMode) -> None:
        self._ensure_write_allowed()
        if hvac_mode not in (HVACMode.OFF, HVACMode.HEAT):
            raise HomeAssistantError(f"地暖不支持模式：{hvac_mode}")
        try:
            await self._client.async_set_floor_power(
                self._tid, self._route, hvac_mode == HVACMode.HEAT
            )
        except ConnectionError as err:
            raise HomeAssistantError(f"控制 {self._attr_name} 失败：{err}") from err

    async def async_turn_on(self) -> None:
        await self.async_set_hvac_mode(HVACMode.HEAT)

    async def async_turn_off(self) -> None:
        await self.async_set_hvac_mode(HVACMode.OFF)

    async def async_set_temperature(self, **kwargs: Any) -> None:
        self._ensure_write_allowed()
        temp = kwargs.get(ATTR_TEMPERATURE)
        hvac_mode = kwargs.get("hvac_mode")
        try:
            if hvac_mode is not None:
                await self.async_set_hvac_mode(HVACMode(hvac_mode))
            if temp is not None:
                await self._client.async_set_floor_temperature(self._tid, self._route, float(temp))
        except ConnectionError as err:
            raise HomeAssistantError(f"设定 {self._attr_name} 温度失败：{err}") from err
