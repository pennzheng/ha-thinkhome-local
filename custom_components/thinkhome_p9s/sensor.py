"""Live dynamic Sensor platform for env sensors (0x32), power meters (0x39), fresh air IAQ (0x17) & gateway stats.

100% backward compatible with v0.4.3 unique_ids and entity counts on existing K8pro/P9C hardware:
extended air-quality (PM2.5/CO2/VOC/HCHO/PM10) and power-quality (PF/freq/temp) sensors are
hot-added on demand ONLY when the physical hardware actually emits those metrics.
"""
from __future__ import annotations

from dataclasses import dataclass
from typing import Any, Callable

from homeassistant.components.sensor import (
    SensorDeviceClass,
    SensorEntity,
    SensorStateClass,
)
from homeassistant.config_entries import ConfigEntry
from homeassistant.const import (
    LIGHT_LUX,
    PERCENTAGE,
    UnitOfElectricCurrent,
    UnitOfElectricPotential,
    UnitOfPower,
    UnitOfTemperature,
)
from homeassistant.core import HomeAssistant
from homeassistant.helpers.entity import EntityCategory
from homeassistant.helpers.entity_platform import AddEntitiesCallback
from homeassistant.helpers.restore_state import RestoreEntity

from . import ThinkHomeRuntime, get_runtime
from .const import BREAKER_HW_TYPES, FAM_ENV_SENSOR, HW_TYPE_ENV_SENSOR, HW_TYPE_K8PRO, HW_TYPE_PANEL_16, PANEL_CLIMATE_TYPE_MAP
from .entity import ThinkHomeEntity
from .protocol import P9SStateStore


# Field, stable entity key, name, device class, unit. The first four are
# pre-created for P9C route 1; other routes/metrics need actual reports.
_METER_FIELDS = (
    ("voltage_v", "voltage", "电压", SensorDeviceClass.VOLTAGE, UnitOfElectricPotential.VOLT),
    ("current_a", "current", "电流", SensorDeviceClass.CURRENT, UnitOfElectricCurrent.AMPERE),
    ("power_w", "power", "功率", SensorDeviceClass.POWER, UnitOfPower.WATT),
    ("energy_raw", "energy_raw", "电量原始计数", None, None),
    ("power_factor", "power_factor", "功率因数", getattr(SensorDeviceClass, "POWER_FACTOR", None), None),
    ("frequency_hz", "frequency", "电网频率", getattr(SensorDeviceClass, "FREQUENCY", None), "Hz"),
    ("reactive_power_var", "reactive_power", "无功功率", getattr(SensorDeviceClass, "REACTIVE_POWER", None), "var"),
    ("apparent_power_va", "apparent_power", "视在功率", getattr(SensorDeviceClass, "APPARENT_POWER", None), "VA"),
    ("energy_kwh", "energy", "电量", getattr(SensorDeviceClass, "ENERGY", None), "kWh"),
)


def _meter_attrs(st: P9SStateStore, key: tuple[str, int]) -> dict[str, Any]:
    meter = st.meters_by_route.get(key)
    attrs = {"route": key[1]}
    for field in ("load_limit_raw", "lower_limit_raw", "upper_limit_raw", "over_limit_action", "meter_ratio"):
        value = getattr(meter, field, None)
        if value is not None:
            attrs[field] = value
    return attrs


def _env_attrs(st: P9SStateStore, tid: str, *routes: int) -> dict[str, Any]:
    settings = {
        str(r): dict(st.resource_settings[tid, FAM_ENV_SENSOR, r])
        for r in routes if (tid, FAM_ENV_SENSOR, r) in st.resource_settings
    }
    return {"settings_by_route": settings} if settings else {}


@dataclass(frozen=True)
class ThinkHomeSensorSpec:
    tid: str
    key: str
    name: str
    value_fn: Callable[[P9SStateStore], Any]
    device_class: SensorDeviceClass | None = None
    state_class: SensorStateClass | None = None
    unit: str | None = None
    entity_category: EntityCategory | None = None
    is_gateway: bool = False
    attrs_fn: Callable[[P9SStateStore], dict[str, Any]] | None = None
    meter_route: int | None = None


class DynamicSensorManager:
    """Hot-adds env, electrical & fresh-air telemetry sensors dynamically as terminals report in."""

    def __init__(
        self,
        runtime: ThinkHomeRuntime,
        async_add_entities: AddEntitiesCallback,
    ) -> None:
        self._runtime = runtime
        self._async_add_entities = async_add_entities
        self._env_created: set[str] = set()
        self._extra_created: set[tuple[str, str]] = set()

    def build_gateway_sensors(self) -> list[ThinkHomeSensor]:
        gw_id = self._runtime.coord_id
        specs = [
            ThinkHomeSensorSpec(
                gw_id,
                "rx_cmd90_count",
                "已接收状态帧数",
                lambda st: st.rx_cmd90_count,
                state_class=SensorStateClass.TOTAL_INCREASING,
                entity_category=EntityCategory.DIAGNOSTIC,
                is_gateway=True,
            ),
            ThinkHomeSensorSpec(
                gw_id,
                "heartbeat_count",
                "心跳计数",
                lambda st: st.heartbeat_count,
                state_class=SensorStateClass.TOTAL_INCREASING,
                entity_category=EntityCategory.DIAGNOSTIC,
                is_gateway=True,
            ),
            ThinkHomeSensorSpec(
                gw_id,
                "discovered_terminal_count",
                "已发现物理终端数",
                lambda st: len(st.discovered_terminals),
                state_class=SensorStateClass.MEASUREMENT,
                entity_category=EntityCategory.DIAGNOSTIC,
                is_gateway=True,
            ),
        ]
        return [ThinkHomeSensor(self._runtime, spec) for spec in specs]

    def _maybe_add_extra(
        self, new_specs: list[ThinkHomeSensorSpec], spec: ThinkHomeSensorSpec
    ) -> None:
        key = (spec.tid, spec.key)
        if key not in self._extra_created:
            self._extra_created.add(key)
            new_specs.append(spec)

    def sync_live_entities(self) -> list[ThinkHomeSensor]:
        new_specs: list[ThinkHomeSensorSpec] = []
        st = self._runtime.client.state

        client = self._runtime.client
        if client.ac_scan is not None:
            self._maybe_add_extra(
                new_specs,
                ThinkHomeSensorSpec(
                    self._runtime.coord_id,
                    "ac_scan",
                    "空调分区扫描",
                    lambda _: client.ac_scan.summary if client.ac_scan else None,
                    entity_category=EntityCategory.DIAGNOSTIC,
                    is_gateway=True,
                    attrs_fn=lambda _: client.ac_scan.snapshot() if client.ac_scan else {},
                ),
            )

        for tid, term in list(self._runtime.terminals.items()):
            # 1. Core environmental sensors (K8pro, 8-in-1 env monitor, or family 0x32)
            if tid not in self._env_created and (
                term.hw_type in (HW_TYPE_K8PRO, HW_TYPE_PANEL_16, HW_TYPE_ENV_SENSOR)
                or 0x32 in term.families_seen
                or tid in st.env_sensors
            ):
                self._env_created.add(tid)
                new_specs.extend(
                    [
                        ThinkHomeSensorSpec(
                            tid,
                            "temperature",
                            "环境温度",
                            lambda s, t=tid: s.env_sensors[t].temp_c if t in s.env_sensors else None,
                            attrs_fn=lambda s, t=tid: _env_attrs(s, t, 2, 0x21, 0x41),
                            device_class=SensorDeviceClass.TEMPERATURE,
                            state_class=SensorStateClass.MEASUREMENT,
                            unit=UnitOfTemperature.CELSIUS,
                        ),
                        ThinkHomeSensorSpec(
                            tid,
                            "humidity",
                            "环境湿度",
                            lambda s, t=tid: s.env_sensors[t].humidity_pct if t in s.env_sensors else None,
                            attrs_fn=lambda s, t=tid: _env_attrs(s, t, 3, 0x22, 0x42),
                            device_class=SensorDeviceClass.HUMIDITY,
                            state_class=SensorStateClass.MEASUREMENT,
                            unit=PERCENTAGE,
                        ),
                        ThinkHomeSensorSpec(
                            tid,
                            "illuminance",
                            "环境光照度",
                            lambda s, t=tid: s.env_sensors[t].illuminance_lux if t in s.env_sensors else None,
                            attrs_fn=lambda s, t=tid: _env_attrs(s, t, 4, 0x23, 0x43),
                            device_class=SensorDeviceClass.ILLUMINANCE,
                            state_class=SensorStateClass.MEASUREMENT,
                            unit=LIGHT_LUX,
                        ),
                    ]
                )

            # Extended 0x32 IAQ metrics (added dynamically only when actually emitted)
            env = st.env_sensors.get(tid)
            if env is not None:
                if env.pm25 is not None:
                    self._maybe_add_extra(
                        new_specs,
                        ThinkHomeSensorSpec(
                            tid, "pm25", "PM2.5",
                            lambda s, t=tid: s.env_sensors[t].pm25 if t in s.env_sensors else None,
                            attrs_fn=lambda s, t=tid: _env_attrs(s, t, 5, 0x24, 0x44),
                            device_class=getattr(SensorDeviceClass, "PM25", None),
                            state_class=SensorStateClass.MEASUREMENT,
                            unit="µg/m³",
                        ),
                    )
                if env.co2 is not None:
                    self._maybe_add_extra(
                        new_specs,
                        ThinkHomeSensorSpec(
                            tid, "co2", "二氧化碳 CO₂",
                            lambda s, t=tid: s.env_sensors[t].co2 if t in s.env_sensors else None,
                            attrs_fn=lambda s, t=tid: _env_attrs(s, t, 6, 0x25, 0x45),
                            device_class=getattr(SensorDeviceClass, "CO2", None),
                            state_class=SensorStateClass.MEASUREMENT,
                            unit="ppm",
                        ),
                    )
                if env.voc is not None:
                    self._maybe_add_extra(
                        new_specs,
                        ThinkHomeSensorSpec(
                            tid, "voc", "VOC",
                            lambda s, t=tid: s.env_sensors[t].voc if t in s.env_sensors else None,
                            attrs_fn=lambda s, t=tid: _env_attrs(s, t, 7, 0x26, 0x46),
                            state_class=SensorStateClass.MEASUREMENT,
                            unit="ppb",
                        ),
                    )
                if env.hcho is not None:
                    self._maybe_add_extra(
                        new_specs,
                        ThinkHomeSensorSpec(
                            tid, "hcho", "甲醛 HCHO",
                            lambda s, t=tid: s.env_sensors[t].hcho if t in s.env_sensors else None,
                            attrs_fn=lambda s, t=tid: _env_attrs(s, t, 8),
                            state_class=SensorStateClass.MEASUREMENT,
                            unit="µg/m³",
                        ),
                    )
                if env.noise_db is not None:
                    self._maybe_add_extra(
                        new_specs,
                        ThinkHomeSensorSpec(
                            tid, "noise_db", "环境噪音",
                            lambda s, t=tid: s.env_sensors[t].noise_db if t in s.env_sensors else None,
                            attrs_fn=lambda s, t=tid: _env_attrs(s, t, 0x27, 0x47),
                            device_class=getattr(SensorDeviceClass, "SOUND_PRESSURE", None),
                            state_class=SensorStateClass.MEASUREMENT,
                            unit="dB",
                        ),
                    )
                if env.pm10 is not None:
                    self._maybe_add_extra(
                        new_specs,
                        ThinkHomeSensorSpec(
                            tid, "pm10", "PM10",
                            lambda s, t=tid: s.env_sensors[t].pm10 if t in s.env_sensors else None,
                            attrs_fn=lambda s, t=tid: _env_attrs(s, t, 9),
                            device_class=getattr(SensorDeviceClass, "PM10", None),
                            state_class=SensorStateClass.MEASUREMENT,
                            unit="µg/m³",
                        ),
                    )

        # Preserve existing route-1 IDs. Never expose a second route under them.
        meter_keys = set(st.meters_by_route)
        meter_keys.update((tid, 1) for tid, term in self._runtime.terminals.items()
                          if term.hw_type in BREAKER_HW_TYPES)
        for tid, route in sorted(meter_keys):
            meter = st.meters_by_route.get((tid, route))
            for field, key, name, device_class, unit in _METER_FIELDS:
                suffix = key if route == 1 else f"{key}_{route}"
                if (tid, suffix) in self._extra_created:
                    continue
                if getattr(meter, field, None) is None and not (
                    route == 1 and key in ("voltage", "current", "power", "energy_raw")
                ):
                    continue
                total = key in ("energy", "energy_raw")
                self._maybe_add_extra(new_specs, ThinkHomeSensorSpec(
                    tid, suffix, name if route == 1 else f"{name} #{route}",
                    lambda s, k=(tid, route), f=field: getattr(s.meters_by_route.get(k), f, None),
                    device_class=device_class,
                    state_class=SensorStateClass.TOTAL_INCREASING if total else SensorStateClass.MEASUREMENT,
                    unit=unit,
                    entity_category=EntityCategory.DIAGNOSTIC if key == "energy_raw" else None,
                    attrs_fn=lambda s, k=(tid, route): _meter_attrs(s, k),
                    meter_route=route,
                ))

        for tid, route in list(st.work_minutes):
            self._maybe_add_extra(
                new_specs,
                ThinkHomeSensorSpec(
                    tid, "work_time" if route == 1 else f"work_time_{route}",
                    "工作时长" if route == 1 else f"工作时长 #{route}",
                    lambda s, key=(tid, route): s.work_minutes.get(key),
                    attrs_fn=lambda s, key=(tid, route): {"route": key[1], "still_running": s.work_running.get(key)},
                    state_class=SensorStateClass.MEASUREMENT,
                    entity_category=EntityCategory.DIAGNOSTIC,
                    unit="min",
                ),
            )

        # P9S receives 0x13/0x14 reports but has no corresponding control path.
        for tid, route in st.water_heaters:
            self._maybe_add_extra(new_specs, ThinkHomeSensorSpec(
                tid, f"water_heater_{route}", f"热水器 #{route} 水温",
                lambda s, k=(tid, route): s.water_heaters[k].current_temp_c,
                device_class=SensorDeviceClass.TEMPERATURE,
                unit=UnitOfTemperature.CELSIUS,
                attrs_fn=lambda s, k=(tid, route): {
                    "route": k[1], "power_on": s.water_heaters[k].power_on,
                    "target_temp_c": s.water_heaters[k].target_temp_c,
                    "heating": s.water_heaters[k].heating,
                },
            ))
        for tid, route in st.machinery_airs:
            self._maybe_add_extra(new_specs, ThinkHomeSensorSpec(
                tid, f"machinery_air_{route}", f"机械新风 #{route} 档位",
                lambda s, k=(tid, route): s.machinery_airs[k].grade,
                attrs_fn=lambda s, k=(tid, route): {"route": k[1], "power_on": s.machinery_airs[k].power_on},
            ))

        # 3. Fresh air (0x17) Application sensors: PM2.5 / VOC / filter / temperature / humidity
        for (tid, route), fa in list(st.fresh_airs.items()):
            if fa.pm25 is not None:
                self._maybe_add_extra(
                    new_specs,
                    ThinkHomeSensorSpec(
                        tid, f"fa_{route}_pm25", f"新风 #{route} PM2.5",
                        lambda s, t=tid, r=route: s.fresh_airs[(t, r)].pm25 if (t, r) in s.fresh_airs else None,
                        device_class=getattr(SensorDeviceClass, "PM25", None),
                        state_class=SensorStateClass.MEASUREMENT,
                        unit="µg/m³",
                    ),
                )
            if fa.room_temp_c is not None:
                self._maybe_add_extra(
                    new_specs,
                    ThinkHomeSensorSpec(
                        tid, f"fa_{route}_room_temp", f"新风 #{route} 室内温度",
                        lambda s, t=tid, r=route: s.fresh_airs[(t, r)].room_temp_c if (t, r) in s.fresh_airs else None,
                        device_class=SensorDeviceClass.TEMPERATURE,
                        state_class=SensorStateClass.MEASUREMENT,
                        unit=UnitOfTemperature.CELSIUS,
                    ),
                )
            if fa.humidity_pct is not None:
                self._maybe_add_extra(
                    new_specs,
                    ThinkHomeSensorSpec(
                        tid, f"fa_{route}_humidity", f"新风 #{route} 室内湿度",
                        lambda s, t=tid, r=route: s.fresh_airs[(t, r)].humidity_pct if (t, r) in s.fresh_airs else None,
                        device_class=SensorDeviceClass.HUMIDITY,
                        state_class=SensorStateClass.MEASUREMENT,
                        unit=PERCENTAGE,
                    ),
                )
            if fa.voc is not None:
                self._maybe_add_extra(
                    new_specs,
                    ThinkHomeSensorSpec(
                        tid, f"fa_{route}_voc", f"新风 #{route} VOC",
                        lambda s, t=tid, r=route: s.fresh_airs[(t, r)].voc if (t, r) in s.fresh_airs else None,
                        state_class=SensorStateClass.MEASUREMENT,
                        unit="ppb",
                    ),
                )
            if fa.filter_status is not None:
                self._maybe_add_extra(
                    new_specs,
                    ThinkHomeSensorSpec(
                        tid, f"fa_{route}_filter", f"新风 #{route} 滤网状态",
                        lambda s, t=tid, r=route: s.fresh_airs[(t, r)].filter_status if (t, r) in s.fresh_airs else None,
                        state_class=SensorStateClass.MEASUREMENT,
                        entity_category=EntityCategory.DIAGNOSTIC,
                    ),
                )
            if fa.outdoor_temp_c is not None:
                self._maybe_add_extra(
                    new_specs,
                    ThinkHomeSensorSpec(
                        tid, f"fa_{route}_outdoor_temp", f"新风 #{route} 室外温度",
                        lambda s, t=tid, r=route: s.fresh_airs[(t, r)].outdoor_temp_c if (t, r) in s.fresh_airs else None,
                        device_class=SensorDeviceClass.TEMPERATURE,
                        state_class=SensorStateClass.MEASUREMENT,
                        unit=UnitOfTemperature.CELSIUS,
                    ),
                )
            if fa.outdoor_humidity_pct is not None:
                self._maybe_add_extra(
                    new_specs,
                    ThinkHomeSensorSpec(
                        tid, f"fa_{route}_outdoor_humidity", f"新风 #{route} 室外湿度",
                        lambda s, t=tid, r=route: s.fresh_airs[(t, r)].outdoor_humidity_pct if (t, r) in s.fresh_airs else None,
                        device_class=SensorDeviceClass.HUMIDITY,
                        state_class=SensorStateClass.MEASUREMENT,
                        unit=PERCENTAGE,
                    ),
                )
            if fa.fault_code is not None:
                self._maybe_add_extra(
                    new_specs,
                    ThinkHomeSensorSpec(
                        tid, f"fa_{route}_fault_code", f"新风 #{route} 故障码",
                        lambda s, t=tid, r=route: s.fresh_airs[(t, r)].fault_code if (t, r) in s.fresh_airs else None,
                        entity_category=EntityCategory.DIAGNOSTIC,
                    ),
                )

        # 4. Per-K8pro diagnostic sensor exposing recorded button & climate bindings (EntityCategory.DIAGNOSTIC)
        for tid, term in list(self._runtime.terminals.items()):
            if term.hw_type in (HW_TYPE_K8PRO, HW_TYPE_PANEL_16):
                def _binding_count(s: P9SStateStore, t: str = tid) -> int:
                    kb = sum(1 for (p, _, _) in s.panel_key_bindings if p == t)
                    cb = sum(1 for (p, _, _) in s.kswitch_bindings if p == t)
                    return kb + cb

                def _binding_attrs(s: P9SStateStore, t: str = tid) -> dict[str, Any]:
                    kbs = [
                        b.to_dict()
                        for (p, _, _), b in sorted(s.panel_key_bindings.items())
                        if p == t
                    ]
                    cbs = [
                        {
                            **b.to_dict(), "climate_type": b.bound_type + 1,
                            "climate_type_name": PANEL_CLIMATE_TYPE_MAP[b.bound_type + 1],
                            "bound": True, "route": b.target_route,
                        }
                        for (p, _, _), b in sorted(s.kswitch_bindings.items())
                        if p == t
                    ]
                    leds = {
                        str(k): v
                        for (p, k), v in sorted(s.panel_key_leds.items())
                        if p == t
                    }
                    last_ev = (
                        s.last_panel_button_event
                        if s.last_panel_button_event and s.last_panel_button_event.get("tid") == t
                        else None
                    )
                    return {
                        "key_bindings": kbs,
                        "climate_bindings": cbs,
                        "key_leds": leds,
                        "learning_active": s.panel_learning_active,
                        "learning_target": s.panel_learning_target,
                        "last_button_press": last_ev,
                    }

                self._maybe_add_extra(
                    new_specs,
                    ThinkHomeSensorSpec(
                        tid,
                        "panel_bindings",
                        "面板按键与温控绑定",
                        _binding_count,
                        state_class=SensorStateClass.MEASUREMENT,
                        entity_category=EntityCategory.DIAGNOSTIC,
                        attrs_fn=_binding_attrs,
                    ),
                )

        new_entities = [ThinkHomeSensor(self._runtime, spec) for spec in new_specs]
        if new_entities:
            self._async_add_entities(new_entities)
        return new_entities


async def async_setup_entry(
    hass: HomeAssistant,
    entry: ConfigEntry,
    async_add_entities: AddEntitiesCallback,
) -> None:
    runtime = get_runtime(hass, entry)
    manager = DynamicSensorManager(runtime, async_add_entities)
    async_add_entities(manager.build_gateway_sensors())
    unsub = runtime.client.add_listener(manager.sync_live_entities)
    entry.async_on_unload(unsub)
    manager.sync_live_entities()


class ThinkHomeSensor(ThinkHomeEntity, RestoreEntity, SensorEntity):
    """Read-only telemetry sensor fed by live P9S CMD 0x90 frames (restores last value on boot)."""

    def __init__(self, runtime: ThinkHomeRuntime, spec: ThinkHomeSensorSpec) -> None:
        super().__init__(runtime, spec.tid, spec.key, is_gateway=spec.is_gateway)
        self._spec = spec
        self._attr_name = spec.name
        self._attr_device_class = spec.device_class
        self._attr_state_class = spec.state_class
        self._attr_native_unit_of_measurement = spec.unit
        self._attr_entity_category = spec.entity_category
        self._restored_value: Any = None

    async def async_added_to_hass(self) -> None:
        await super().async_added_to_hass()
        if self._spec.is_gateway:
            return
        last = await self.async_get_last_state()
        if last is not None and last.state not in (None, "unknown", "unavailable"):
            try:
                val = float(last.state)
                int_keys = ("illuminance", "energy_raw", "pm25", "co2", "voc", "hcho", "pm10")
                self._restored_value = int(val) if self._spec.key in int_keys or self._spec.key.endswith(("_pm25", "_co2", "_voc")) else val
            except ValueError:
                pass

    @property
    def available(self) -> bool:
        if self._spec.meter_route is not None:
            meter = self._client.state.meters_by_route.get((self._tid, self._spec.meter_route))
            if meter is not None and meter.online is False:
                return False
        return super().available

    @property
    def native_value(self) -> Any:
        live = self._spec.value_fn(self._client.state)
        if live is not None:
            return live
        return self._restored_value

    @property
    def extra_state_attributes(self) -> dict[str, Any] | None:
        if self._spec.attrs_fn is None:
            return None
        return self._spec.attrs_fn(self._client.state)
