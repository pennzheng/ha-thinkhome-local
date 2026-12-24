"""Shared base entity for live dynamically discovered ThinkHome Local devices."""
from __future__ import annotations

from typing import Callable

from homeassistant.helpers.device_registry import DeviceInfo
from homeassistant.helpers.entity import Entity

from . import ThinkHomeRuntime
from .const import DOMAIN, HW_TYPE_CATALOG, HW_TYPE_P9S


class ThinkHomeEntity(Entity):
    """Base push-updated entity bound to a ThinkHome P9S gateway or live sub-device."""

    _attr_should_poll = False
    _attr_has_entity_name = True

    def __init__(
        self,
        runtime: ThinkHomeRuntime,
        tid: str,
        unique_suffix: str,
        *,
        is_gateway: bool = False,
    ) -> None:
        self._runtime = runtime
        self._client = runtime.client
        self._tid = tid.upper()
        self._is_gateway = is_gateway
        self._attr_unique_id = f"thinkhome_p9s_{self._tid.lower()}_{unique_suffix}"
        self._unsub: Callable[[], None] | None = None

    @property
    def available(self) -> bool:
        return self._client.state.connected

    @property
    def device_info(self) -> DeviceInfo:
        st = self._client.state
        if self._is_gateway:
            suffix = self._runtime.coord_id[-4:]
            profile = HW_TYPE_CATALOG[HW_TYPE_P9S]
            return DeviceInfo(
                identifiers={(DOMAIN, self._runtime.coord_id)},
                manufacturer="ThinkHome",
                name=f"{profile.display_name} ({suffix})",
                model=profile.model,
                sw_version=st.fw_version,
            )

        term = st.discovered_terminals.get(self._tid)
        bound = st.bound_terminals.get(self._tid, {})
        sw_version = bound.get("version") or (term.fw_version if term else None)
        info = DeviceInfo(
            identifiers={(DOMAIN, self._tid)},
            manufacturer="ThinkHome",
            name=term.default_device_name if term else f"ThinkHome {self._tid[-4:]}",
            model=term.model if term else "ThinkHome Device",
            sw_version=sw_version,
        )
        return info

    async def async_added_to_hass(self) -> None:
        await super().async_added_to_hass()
        self._unsub = self._client.add_listener(self._handle_state_update)

    async def async_will_remove_from_hass(self) -> None:
        if self._unsub is not None:
            self._unsub()
            self._unsub = None

    def _handle_state_update(self) -> None:
        self.async_write_ha_state()
