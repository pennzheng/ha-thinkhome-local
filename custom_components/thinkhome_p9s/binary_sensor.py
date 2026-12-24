"""Binary sensor platform for ThinkHome P9S gateway, P9X-CL connectivity & security zones (0x31)."""
from __future__ import annotations

from typing import Any

from homeassistant.components.binary_sensor import (
    BinarySensorDeviceClass,
    BinarySensorEntity,
)
from homeassistant.config_entries import ConfigEntry
from homeassistant.core import HomeAssistant
from homeassistant.helpers.entity import EntityCategory
from homeassistant.helpers.entity_platform import AddEntitiesCallback

from . import ThinkHomeRuntime, get_runtime
from .const import FAM_SECURITY, HW_TYPE_ENV_SENSOR, HW_TYPE_P9X_CL, HW_TYPE_SECURITY
from .entity import ThinkHomeEntity
from .protocol import SecurityZoneState


class DynamicReadOnlyTerminalManager:
    """Hot-adds connectivity entities (P9X-CL) and security sensor zones (family 0x31)."""

    def __init__(
        self,
        runtime: ThinkHomeRuntime,
        async_add_entities: AddEntitiesCallback,
    ) -> None:
        self._runtime = runtime
        self._async_add_entities = async_add_entities
        self._created: set[str] = set()
        self._flags_created: set[tuple[str, int, str]] = set()
        self._sec_created: set[tuple[str, int]] = set()

    def sync_live_entities(self) -> list[BinarySensorEntity]:
        new_entities: list[BinarySensorEntity] = []
        st = self._runtime.client.state

        for tid, term in list(self._runtime.terminals.items()):
            if tid not in self._created and term.hw_type == HW_TYPE_P9X_CL:
                self._created.add(tid)
                new_entities.append(ThinkHomeReadOnlyTerminalStatus(self._runtime, tid))
            if term.hw_type == HW_TYPE_SECURITY and (tid, 1) not in self._sec_created:
                self._sec_created.add((tid, 1))
                new_entities.append(ThinkHomeSecurityZone(self._runtime, tid, 1))

        for tid, zone in list(st.security_zones.keys()):
            if (tid, zone) not in self._sec_created:
                self._sec_created.add((tid, zone))
                new_entities.append(ThinkHomeSecurityZone(self._runtime, tid, zone))

        for sources, fields in (
            (st.meters_by_route, ("comm_fault", "overload", "protection", "operating_status")),
            (st.security_zones, ("battery_low", "tamper")),
        ):
            for (tid, route), source in sources.items():
                for field in fields:
                    key = (tid, route, field)
                    if key not in self._flags_created and getattr(source, field) is not None:
                        self._flags_created.add(key)
                        new_entities.append(ThinkHomeReportFlag(self._runtime, tid, route, field))

        if new_entities:
            self._async_add_entities(new_entities)
        return new_entities


async def async_setup_entry(
    hass: HomeAssistant,
    entry: ConfigEntry,
    async_add_entities: AddEntitiesCallback,
) -> None:
    runtime = get_runtime(hass, entry)
    async_add_entities([ThinkHomeGatewayConnectivity(runtime)])
    manager = DynamicReadOnlyTerminalManager(runtime, async_add_entities)
    unsub = runtime.client.add_listener(manager.sync_live_entities)
    entry.async_on_unload(unsub)
    manager.sync_live_entities()


class ThinkHomeReportFlag(ThinkHomeEntity, BinarySensorEntity):
    """Independent flags: e.g. E3 standby must never clear an E2 trip."""

    _NAMES = {
        "comm_fault": "电表通信故障", "overload": "过载保护",
        "protection": "上下限保护", "operating_status": "电表预警",
        "battery_low": "防区低电量", "tamper": "防区防拆",
    }

    def __init__(self, runtime: ThinkHomeRuntime, tid: str, route: int, field: str) -> None:
        super().__init__(runtime, tid, f"{field}_{route}")
        self._key = (tid, route)
        self._field = field
        self._attr_name = f"{self._NAMES[field]} #{route}"
        self._attr_device_class = {
            "battery_low": BinarySensorDeviceClass.BATTERY,
            "tamper": BinarySensorDeviceClass.TAMPER,
        }.get(field, BinarySensorDeviceClass.PROBLEM)

    @property
    def available(self) -> bool:
        # Keep communication faults visible even when this meter reports offline.
        if self._field in ("overload", "protection", "operating_status"):
            meter = self._client.state.meters_by_route.get(self._key)
            if meter is not None and meter.online is False:
                return False
        return super().available

    @property
    def is_on(self) -> bool | None:
        st = self._client.state
        sources = st.security_zones if self._field in ("battery_low", "tamper") else st.meters_by_route
        value = getattr(sources.get(self._key), self._field, None)
        if value is None:
            return None
        return value == 2 if self._field == "operating_status" else bool(value)

    @property
    def extra_state_attributes(self) -> dict[str, Any]:
        attrs = {"terminal_id": self._tid, "route": self._key[1]}
        meter = self._client.state.meters_by_route.get(self._key)
        if meter is not None:
            if self._field == "protection" and meter.protection is not None:
                attrs["protection"] = ("clear", "lower", "upper")[meter.protection]
                attrs["value_raw"] = meter.protection_value_raw
                if meter.protection_value_raw is not None:
                    attrs["value"] = meter.protection_value_raw // 100
            elif self._field == "overload":
                attrs["value_raw"] = meter.overload_value
            elif self._field == "operating_status" and meter.operating_status is not None:
                attrs["status"] = ("normal", "standby", "warning")[meter.operating_status]
        return attrs


class ThinkHomeSecurityZone(ThinkHomeEntity, BinarySensorEntity):
    """Security / alarm or PIR motion binary sensor zone (family 0x31)."""

    def __init__(self, runtime: ThinkHomeRuntime, tid: str, zone: int) -> None:
        super().__init__(runtime, tid, f"sec_zone_{zone}")
        self._zone = zone
        term = runtime.terminals.get(tid)
        if term is not None and term.hw_type == HW_TYPE_ENV_SENSOR:
            self._attr_device_class = getattr(
                BinarySensorDeviceClass, "MOTION", BinarySensorDeviceClass.CONNECTIVITY
            )
            self._attr_name = "人体移动感应" if zone == 25 else f"人体移动感应 #{zone}"
        else:
            self._attr_device_class = getattr(
                BinarySensorDeviceClass, "SAFETY", BinarySensorDeviceClass.CONNECTIVITY
            )
            self._attr_name = f"安防防区 #{zone}"

    def _sec(self) -> SecurityZoneState | None:
        return self._client.state.security_zones.get((self._tid, self._zone))

    @property
    def is_on(self) -> bool | None:
        sec = self._sec()
        return sec.triggered if sec else None

    @property
    def extra_state_attributes(self) -> dict[str, Any]:
        sec = self._sec()
        return {
            "terminal_id": self._tid,
            "zone": self._zone,
            "settings": dict(self._client.state.resource_settings.get((self._tid, FAM_SECURITY, self._zone), {})),
            "armed": sec.armed if sec else None,
            "battery_pct": sec.battery_pct if sec else None,
            "battery_low": sec.battery_low if sec else None,
            "transmitter_battery_fault": sec.transmitter_battery_fault if sec else None,
            "tamper": sec.tamper if sec else None,
            "rssi": sec.rssi if sec else None,
            "rssi_raw": sec.rssi_raw if sec else None,
            "event": sec.event if sec else None,
            "event_value": sec.event_value if sec else None,
        }


class ThinkHomeReadOnlyTerminalStatus(ThinkHomeEntity, BinarySensorEntity):
    """Diagnostic connectivity sensor for P9X-CL curtain controller."""

    _attr_device_class = BinarySensorDeviceClass.CONNECTIVITY
    _attr_entity_category = EntityCategory.DIAGNOSTIC

    def __init__(self, runtime: ThinkHomeRuntime, tid: str) -> None:
        super().__init__(runtime, tid, "online")
        self._attr_name = "在线状态"

    @property
    def is_on(self) -> bool:
        return self._client.state.connected and self._tid in self._client.state.bound_terminals

    @property
    def extra_state_attributes(self) -> dict[str, Any]:
        st = self._client.state
        term = st.discovered_terminals.get(self._tid)
        bound = st.bound_terminals.get(self._tid, {})
        return {
            "terminal_id": self._tid,
            "hw_type": bound.get("hw_type"),
            "fw_version": bound.get("version") or (term.fw_version if term else None),
            "physical_num": bound.get("physical_num"),
            "write_allowed": self._runtime.write_allowed,
        }


class ThinkHomeGatewayConnectivity(ThinkHomeEntity, BinarySensorEntity):
    """Indicates whether P9S TCP 3030 session is connected and active."""

    _attr_device_class = BinarySensorDeviceClass.CONNECTIVITY
    _attr_entity_category = EntityCategory.DIAGNOSTIC

    def __init__(self, runtime: ThinkHomeRuntime) -> None:
        super().__init__(runtime, runtime.coord_id, "gateway_ready", is_gateway=True)
        self._attr_name = "网关在线状态"

    @property
    def available(self) -> bool:
        return True

    @property
    def is_on(self) -> bool:
        return self._client.state.connected and self._client.state.ready

    @property
    def extra_state_attributes(self) -> dict[str, Any]:
        st = self._client.state
        return {
            "host": self._client.host,
            "port": self._client.port,
            "ip_migrations": self._client.ip_migration_count,
            "coord_id": st.coord_id or self._runtime.coord_id,
            "host_tid": st.host_tid,
            "mac": st.mac,
            "fw_version": st.fw_version,
            "discovered_terminals": len(st.discovered_terminals),
            "bound_terminals": len(st.bound_terminals),
            "rx_frames": st.rx_frame_count,
            "rx_cmd90": st.rx_cmd90_count,
            "heartbeats": st.heartbeat_count,
        }
