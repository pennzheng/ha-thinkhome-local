"""Live dynamic Lock platform for ThinkHome F1/E1 smart door locks (sel=0x0F, family 0x91, d18=0xD1)."""
from __future__ import annotations

from typing import Any

from homeassistant.components.lock import LockEntity
from homeassistant.config_entries import ConfigEntry
from homeassistant.core import HomeAssistant
from homeassistant.exceptions import HomeAssistantError
from homeassistant.helpers.entity_platform import AddEntitiesCallback

from . import ThinkHomeRuntime, get_runtime
from .const import FAM_LEGACY_LOCK
from .entity import ThinkHomeEntity


class DynamicLockManager:
    """Hot-adds family 0x22 legacy locks and explicitly registered F1/0x91 locks."""

    def __init__(
        self,
        runtime: ThinkHomeRuntime,
        async_add_entities: AddEntitiesCallback,
    ) -> None:
        self._runtime = runtime
        self._async_add_entities = async_add_entities
        self._created_legacy: set[tuple[str, int]] = set()
        self._created_f1: set[tuple[str, int]] = set()

    def sync_live_entities(self) -> list[LockEntity]:
        new_entities: list[LockEntity] = []
        st = self._runtime.client.state
        for tid, route in list(st.legacy_locks.keys()):
            if (tid, route) not in self._created_legacy:
                self._created_legacy.add((tid, route))
                new_entities.append(ThinkHomeLegacyLock(self._runtime, tid, route))
        for tid, route in list(st.f1_locks.keys()):
            if (tid, route) not in self._created_f1:
                self._created_f1.add((tid, route))
                new_entities.append(ThinkHomeF1Lock(self._runtime, tid, route))
        if new_entities:
            self._async_add_entities(new_entities)
        return new_entities


async def async_setup_entry(
    hass: HomeAssistant,
    entry: ConfigEntry,
    async_add_entities: AddEntitiesCallback,
) -> None:
    runtime = get_runtime(hass, entry)
    manager = DynamicLockManager(runtime, async_add_entities)
    unsub = runtime.client.add_listener(manager.sync_live_entities)
    entry.async_on_unload(unsub)
    manager.sync_live_entities()


class ThinkHomeF1Lock(ThinkHomeEntity, LockEntity):
    """Smart door lock controlled via P9S sel=0x0F, family 0x91, d18=0xD1."""

    def __init__(self, runtime: ThinkHomeRuntime, tid: str, route: int = 1) -> None:
        super().__init__(runtime, tid, f"lock_route_{route}")
        self._route = route
        self._attr_name = f"智能门锁 #{route}"

    @property
    def is_locked(self) -> bool | None:
        st = self._client.state.f1_locks.get((self._tid, self._route))
        return st.locked if st else None

    async def async_lock(self, **kwargs: Any) -> None:
        if not self._runtime.write_allowed:
            raise HomeAssistantError("当前处于全局只读模式，请在集成「配置」中关闭只读模式后再操作。")
        await self._client.async_set_f1_lock(self._tid, unlock=False)

    async def async_unlock(self, **kwargs: Any) -> None:
        if not self._runtime.write_allowed:
            raise HomeAssistantError("当前处于全局只读模式，请在集成「配置」中关闭只读模式后再操作。")
        await self._client.async_set_f1_lock(self._tid, unlock=True)


class ThinkHomeLegacyLock(ThinkHomeEntity, LockEntity):
    """Traditional wired electric lock (family 0x22, Application ElectricLockAct)."""

    def __init__(self, runtime: ThinkHomeRuntime, tid: str, route: int = 1) -> None:
        super().__init__(runtime, tid, f"legacy_lock_route_{route}")
        self._route = route
        self._attr_name = f"传统电锁 #{route}"

    @property
    def available(self) -> bool:
        st = self._lock()
        return super().available and st is not None and st.online is not False

    def _lock(self):
        return self._client.state.legacy_locks.get((self._tid, self._route))

    @property
    def is_locked(self) -> bool | None:
        st = self._lock()
        return st.locked if st else None

    @property
    def extra_state_attributes(self) -> dict[str, Any]:
        st = self._lock()
        return {
            "terminal_id": self._tid,
            "route": self._route,
            "write_allowed": self._runtime.write_allowed,
            "online": st.online if st else None,
            "alarm": st.alarm if st else None,
            "settings": dict(self._client.state.resource_settings.get((self._tid, FAM_LEGACY_LOCK, self._route), {})),
            "event": st.event if st else None,
            "error_code": st.error_code if st else None,
        }

    def _ensure_write_allowed(self) -> None:
        if not self._runtime.write_allowed:
            raise HomeAssistantError("当前处于全局只读模式，请在集成「配置」中关闭只读模式后再操作。")

    async def async_lock(self, **kwargs: Any) -> None:
        self._ensure_write_allowed()
        await self._client.async_set_legacy_lock(self._tid, 0, route=self._route)

    async def async_unlock(self, **kwargs: Any) -> None:
        self._ensure_write_allowed()
        await self._client.async_set_legacy_lock(self._tid, 1, route=self._route)

    async def async_cancel_alarm(self) -> None:
        self._ensure_write_allowed()
        await self._client.async_set_legacy_lock(self._tid, 3, route=self._route)
