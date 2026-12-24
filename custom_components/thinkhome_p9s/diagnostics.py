"""Diagnostics support for ThinkHome Local (Download Diagnostics in HA UI)."""
from __future__ import annotations

from dataclasses import asdict
from typing import Any

from homeassistant.config_entries import ConfigEntry
from homeassistant.core import HomeAssistant

from . import get_runtime
from .const import DOMAIN


def _mask_tid(tid: str | None) -> str | None:
    """Keep 4-char hardware prefix + 4-char suffix for correlation while redacting middle bytes."""
    if not tid:
        return tid
    clean = str(tid).strip().upper()
    if len(clean) == 16:
        return f"{clean[:4]}****{clean[-4:]}"
    if len(clean) > 6:
        return f"{clean[:2]}****{clean[-2:]}"
    return "**REDACTED**"


def _mask_host(host: str | None) -> str | None:
    if not host:
        return host
    parts = str(host).split(".")
    if len(parts) == 4:
        return f"x.x.x.{parts[3]}"
    return "**REDACTED**"


def _mask_mac(mac: str | None) -> str | None:
    if not mac:
        return mac
    parts = str(mac).split(":")
    if len(parts) == 6:
        return f"{parts[0]}:{parts[1]}:XX:XX:XX:{parts[5]}"
    return "**REDACTED**"


def build_diagnostics_payload(runtime: Any, entry: ConfigEntry) -> dict[str, Any]:
    """Build a privacy-redacted, protocol-complete diagnostic snapshot for issue debugging."""
    client = runtime.client
    st = client.state

    terminals_out: list[dict[str, Any]] = []
    for tid, term in sorted(st.discovered_terminals.items()):
        bound = st.bound_terminals.get(tid, {})
        terminals_out.append(
            {
                "tid": _mask_tid(tid),
                "hw_type": f"0x{term.hw_type:04X}" if term.hw_type is not None else bound.get("hw_type"),
                "product": term.product,
                "model": term.model,
                "fw_version": term.fw_version or bound.get("version"),
                "physical_num": term.physical_num,
                "bound_in_session": tid in client._session_bound,  # noqa: SLF001
                "families_seen": [f"0x{fam:02X}" for fam in sorted(term.families_seen)],
                "switch_channels": sorted(term.switch_channels),
                "dimmer_channels": sorted(term.dimmer_channels),
                "rgbw_routes": sorted(term.rgbw_routes),
                "ac_routes": sorted(term.ac_routes),
                "ac_routes_last_session": sorted(st.ac_session_routes.get(tid, ())),
                "ac_last_da_report": st.ac_da_reports.get(tid),
                "px_profile": st.px_profiles.get(tid),
                "px_operating_mode": st.px_operating_modes.get(tid),
                "floor_routes": sorted(term.floor_routes),
                "fresh_air_routes": sorted(term.fresh_air_routes),
                "music_routes": sorted(term.music_routes),
                "curtain_routes": sorted(term.curtain_routes),
                "security_zones": sorted(term.security_zones),
                "f1_lock_routes": sorted(term.f1_lock_routes),
                "water_heater_routes": sorted(term.water_heater_routes),
                "machinery_air_routes": sorted(term.machinery_air_routes),
            }
        )

    ac_zones_out: list[dict[str, Any]] = []
    for (tid, route), zone in sorted(st.ac_zones.items()):
        ac_zones_out.append(
            {
                "tid": _mask_tid(tid),
                "route": route,
                "passes_entity_filter": (tid, route) in st.known_ac_routes,
                **asdict(zone),
            }
        )

    floor_zones_out = [
        {"tid": _mask_tid(tid), "route": route, **asdict(zone)}
        for (tid, route), zone in sorted(st.floor_zones.items())
    ]

    env_sensors_out = [
        {"tid": _mask_tid(tid), **asdict(env)}
        for tid, env in sorted(st.env_sensors.items())
    ]

    dimmer_groups_out = [
        {"tid": _mask_tid(tid), "route": route, **asdict(grp)}
        for (tid, route), grp in sorted(st.dimmer_groups.items())
    ]

    driver_types_out = [
        {"tid": _mask_tid(tid), "route": route, "driver_type": value}
        for (tid, route), value in sorted(st.driver_types.items())
    ]

    fresh_airs_out = [
        {"tid": _mask_tid(tid), "route": route, **asdict(fa)}
        for (tid, route), fa in sorted(st.fresh_airs.items())
    ]

    legacy_locks_out = [
        {"tid": _mask_tid(tid), "route": route, **asdict(lock)}
        for (tid, route), lock in sorted(st.legacy_locks.items())
    ]

    kswitch_bindings_out = [
        {
            "panel_tid": _mask_tid(b.panel_tid),
            "panel_route": b.panel_route,
            "bound_type": b.bound_type,
            "target_tid": _mask_tid(b.target_tid),
            "target_route": b.target_route,
            "direct_connection": b.direct_connection,
            "updated_at": b.updated_at,
        }
        for b in sorted(
            st.kswitch_bindings.values(),
            key=lambda item: (item.panel_tid, item.panel_route),
        )
    ]

    water_heaters_out = [
        {"tid": _mask_tid(tid), "route": route, **asdict(wh)}
        for (tid, route), wh in sorted(st.water_heaters.items())
    ]

    machinery_airs_out = [
        {"tid": _mask_tid(tid), "route": route, **asdict(air)}
        for (tid, route), air in sorted(st.machinery_airs.items())
    ]

    remote_controls_out = [
        {
            "tid": _mask_tid(tid),
            "family": f"0x{family:02X}",
            "route": route,
            "last_ok": state.last_ok,
            "last_ts": state.last_ts,
        }
        for (tid, family, route), state in sorted(st.remote_controls.items())
    ]

    raw_devices_out = [
        {
            "tid": _mask_tid(tid),
            "family": f"0x{fam:02X}",
            "route": route,
            "last_attr_hex": rd.last_attr.hex().upper(),
        }
        for (tid, fam, route), rd in sorted(st.raw_devices.items())
    ]

    cmd07_samples_out = [
        {
            "tid": _mask_tid(tid),
            "subtype": sub,
            "payload_hex": info.get("payload_hex"),
            "last_ts": info.get("last_ts"),
        }
        for (tid, sub), info in sorted(st.cmd07_samples.items())
    ]

    cmd90_samples_out = [
        {
            "tid": _mask_tid(tid),
            "sub_cmd": f"0x{sub_cmd:02X}",
            "family": f"0x{fam:02X}",
            "route_key": route_key,
            "body_hex": info.get("body_hex"),
            "count": info.get("count"),
            "last_ts": info.get("last_ts"),
        }
        for (tid, sub_cmd, fam, route_key), info in sorted(st.cmd90_samples.items())
    ]

    recent_frames_out: list[dict[str, Any]] = []
    for item in st.recent_frames[-80:]:
        cp = dict(item)
        if "tid" in cp:
            cp["tid"] = _mask_tid(cp["tid"])
        recent_frames_out.append(cp)

    return {
        "integration": DOMAIN,
        "entry": {
            "entry_id": entry.entry_id,
            "read_only": runtime.read_only,
            "options": dict(entry.options or {}),
        },
        "gateway": {
            "host_masked": _mask_host(client.host),
            "port": client.port,
            "coord_id": _mask_tid(st.coord_id or runtime.coord_id),
            "host_tid": _mask_tid(st.host_tid),
            "mac_masked": _mask_mac(st.mac),
            "fw_version": st.fw_version,
            "connected": st.connected,
            "ready": st.ready,
            "rx_frame_count": st.rx_frame_count,
            "rx_cmd90_count": st.rx_cmd90_count,
            "heartbeat_count": st.heartbeat_count,
            "heartbeat_sessions": client.heartbeat_diagnostics(),
            "seconds_since_heartbeat": client.heartbeat_age,
            "silent_seconds": client.silent_seconds,
            "control_reconnects": client.control_reconnects,
            "ip_migration_count": client.ip_migration_count,
            "read_timeout_s": client.read_timeout,
            "gateway_time": st.gateway_time,
            "last_time_sync_iso": st.last_time_sync_iso,
            "time_sync_count": st.time_sync_count,
            **st.clock_diagnostics(),
        },
        "terminals": terminals_out,
        "ac_zones": ac_zones_out,
        "ac_scan": client.ac_scan.snapshot() if client.ac_scan else None,
        "floor_zones": floor_zones_out,
        "env_sensors": env_sensors_out,
        "power_meters": [
            {"tid": _mask_tid(tid), "route": route, **asdict(meter)}
            for (tid, route), meter in sorted(st.meters_by_route.items())
        ],
        "resource_settings": [
            {"tid": _mask_tid(tid), "family": f"0x{family:02X}", "route": route, **settings}
            for (tid, family, route), settings in sorted(st.resource_settings.items())
        ],
        "dimmer_groups": dimmer_groups_out,
        "driver_types": driver_types_out,
        "fresh_airs": fresh_airs_out,
        "legacy_locks": legacy_locks_out,
        "kswitch_bindings": kswitch_bindings_out,
        "water_heaters": water_heaters_out,
        "machinery_airs": machinery_airs_out,
        "remote_controls": remote_controls_out,
        "system_settings": {
            f"{_mask_tid(tid)}/{route}": {f"0x{op:02X}": value for op, value in sorted(vals.items())}
            for (tid, route), vals in sorted(st.system_settings.items())
        },
        "raw_devices": raw_devices_out,
        "panel_bindings": {
            "key_bindings_count": len(st.panel_key_bindings),
            "climate_bindings_count": len(st.kswitch_bindings),
            "learning_active": st.panel_learning_active,
        },
        "cmd07_samples": cmd07_samples_out,
        "cmd90_samples": cmd90_samples_out,
        "recent_frames": recent_frames_out,
    }


async def async_get_config_entry_diagnostics(
    hass: HomeAssistant, entry: ConfigEntry
) -> dict[str, Any]:
    """Return diagnostics for a ThinkHome P9S config entry."""
    runtime = get_runtime(hass, entry)
    return build_diagnostics_payload(runtime, entry)
