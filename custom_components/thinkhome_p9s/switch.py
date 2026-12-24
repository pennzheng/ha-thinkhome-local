"""Live dynamic Switch platform for ThinkHome P9C & single-channel relay switches.

Entities are created dynamically on the fly whenever P9S reports a P9C (0x001A)
via CMD 0x07 sub5 (or an unfamiliar single-channel family 0x11 terminal).
All switches are controllable by default (no implicit read-only lock).
"""
from __future__ import annotations

from typing import Any

from homeassistant.components.switch import SwitchEntity
from homeassistant.config_entries import ConfigEntry
from homeassistant.core import HomeAssistant
from homeassistant.exceptions import HomeAssistantError
from homeassistant.helpers.entity import EntityCategory
from homeassistant.helpers.entity_platform import AddEntitiesCallback
from homeassistant.helpers.restore_state import RestoreEntity

from . import ThinkHomeRuntime, get_runtime
from .const import (
    BREAKER_HW_TYPES,
    HW_TYPE_P4DC,
    HW_TYPE_P8C,
    HW_TYPE_RELAY_8CH_A,
    PANEL_HW_TYPES,
    PANEL_ITEM_POWER,
    PANEL_ITEM_TEMP,
    PANEL_ITEM_TIME,
)
from .entity import ThinkHomeEntity


_PANEL_DISPLAY_ITEMS: tuple[tuple[int, str, str, str], ...] = (
    (PANEL_ITEM_TIME, "panel_show_time", "屏幕显示时间", "mdi:clock-digital"),
    (PANEL_ITEM_TEMP, "panel_show_temp", "屏幕显示温度", "mdi:thermometer"),
    (PANEL_ITEM_POWER, "panel_show_power", "屏幕显示用电量", "mdi:lightning-bolt"),
)


class DynamicSwitchManager:
    """Hot-adds switch entities in real time as P9S discovers P9C breakers & K8pro panels."""

    def __init__(
        self,
        runtime: ThinkHomeRuntime,
        async_add_entities: AddEntitiesCallback,
    ) -> None:
        self._runtime = runtime
        self._async_add_entities = async_add_entities
        self._created: set[str] = set()
        self._panel_created: set[str] = set()

    def sync_live_entities(self) -> list[SwitchEntity]:
        new_entities: list[SwitchEntity] = []
        st = self._runtime.client.state
        for tid, term in list(self._runtime.terminals.items()):
            if tid not in self._created:
                is_p9c = term.hw_type in BREAKER_HW_TYPES
                is_unknown_single_relay = (
                    term.hw_type not in BREAKER_HW_TYPES
                    and term.hw_type not in (HW_TYPE_P4DC, HW_TYPE_P8C, HW_TYPE_RELAY_8CH_A)
                    and term.switch_channels == [1]
                    and term.hw_type is not None
                )
                if is_p9c or is_unknown_single_relay:
                    self._created.add(tid)
                    new_entities.append(ThinkHomeRelaySwitch(self._runtime, tid))
            if tid not in self._panel_created and (
                term.hw_type in PANEL_HW_TYPES or tid in st.panel_displays
            ):
                self._panel_created.add(tid)
                for item, suffix, label, icon in _PANEL_DISPLAY_ITEMS:
                    new_entities.append(
                        ThinkHomePanelDisplaySwitch(self._runtime, tid, item, suffix, label, icon)
                    )
        for tid in list(st.panel_displays.keys()):
            if tid not in self._panel_created:
                self._panel_created.add(tid)
                for item, suffix, label, icon in _PANEL_DISPLAY_ITEMS:
                    new_entities.append(
                        ThinkHomePanelDisplaySwitch(self._runtime, tid, item, suffix, label, icon)
                    )
        if new_entities:
            self._async_add_entities(new_entities)
        return new_entities


async def async_setup_entry(
    hass: HomeAssistant,
    entry: ConfigEntry,
    async_add_entities: AddEntitiesCallback,
) -> None:
    runtime = get_runtime(hass, entry)
    manager = DynamicSwitchManager(runtime, async_add_entities)
    unsub = runtime.client.add_listener(manager.sync_live_entities)
    entry.async_on_unload(unsub)
    manager.sync_live_entities()


class ThinkHomeRelaySwitch(ThinkHomeEntity, SwitchEntity):
    """Single-channel smart breaker / relay switch (P9C CH1) — writable by default."""

    def __init__(self, runtime: ThinkHomeRuntime, tid: str) -> None:
        super().__init__(runtime, tid, "ch1")
        self._channel = 1
        self._attr_name = "开关"

    @property
    def available(self) -> bool:
        return super().available and (self._tid, self._channel) not in self._client.state.offline_relays

    @property
    def is_on(self) -> bool | None:
        return self._client.state.switches.get((self._tid, self._channel))

    @property
    def extra_state_attributes(self) -> dict[str, Any]:
        st = self._client.state
        term = st.discovered_terminals.get(self._tid)
        meter = st.meters_by_route.get((self._tid, self._channel))
        attrs: dict[str, Any] = {
            "terminal_id": self._tid,
            "channel": self._channel,
            "physical_num": term.physical_num if term else None,
            "write_allowed": self._runtime.write_allowed,
        }
        if meter is not None:
            attrs["voltage_v"] = meter.voltage_v
            attrs["current_a"] = meter.current_a
            attrs["power_w"] = meter.power_w
        return attrs

    async def _async_set_state(self, on: bool) -> None:
        if not self._runtime.write_allowed:
            raise HomeAssistantError("当前处于全局只读模式，请在集成「配置」中关闭只读模式后再操作。")
        try:
            # P9C smart breakers run on the slower 9600 bps RS-485 bus and may report state
            # via the next periodic CMD 0x90 (0x81) poll rather than a fast 0x11 ack.
            await self._client.async_set_switch(
                self._tid,
                self._channel,
                on,
                wait_ack=True,
                timeout=6.0,
                raise_on_timeout=False,
            )
        except ConnectionError as err:
            reason = str(err) or type(err).__name__
            raise HomeAssistantError(f"控制 {self._tid} 开关失败：{reason}") from err

    async def async_turn_on(self, **kwargs: Any) -> None:
        await self._async_set_state(True)

    async def async_turn_off(self, **kwargs: Any) -> None:
        await self._async_set_state(False)


class ThinkHomePanelDisplaySwitch(ThinkHomeEntity, RestoreEntity, SwitchEntity):
    """Per-K8pro screen alternating display item switch (family 0x62 op=0xA1)."""

    _attr_entity_category = EntityCategory.CONFIG

    def __init__(
        self,
        runtime: ThinkHomeRuntime,
        tid: str,
        item: int,
        unique_suffix: str,
        name: str,
        icon: str,
    ) -> None:
        super().__init__(runtime, tid, unique_suffix)
        self._item = item
        self._attr_entity_registry_enabled_default = item != PANEL_ITEM_POWER
        self._attr_name = name
        self._attr_icon = icon
        self._restored_on: bool | None = None

    async def async_added_to_hass(self) -> None:
        await super().async_added_to_hass()
        if self._live_state() is None:
            last = await self.async_get_last_state()
            if last is not None and last.state in ("on", "off"):
                self._restored_on = last.state == "on"

    def _live_state(self) -> bool | None:
        pd = self._client.state.panel_displays.get(self._tid)
        if pd is None:
            return None
        if self._item == PANEL_ITEM_TIME:
            return pd.show_time
        if self._item == PANEL_ITEM_TEMP:
            return pd.show_temp
        if self._item == PANEL_ITEM_POWER:
            return pd.show_power
        return None

    @property
    def is_on(self) -> bool | None:
        live = self._live_state()
        return live if live is not None else self._restored_on

    @property
    def extra_state_attributes(self) -> dict[str, Any]:
        return {
            "terminal_id": self._tid,
            "panel_item": self._item,
            "state_source": "gateway" if self._live_state() is not None else (
                "restored" if self._restored_on is not None else "unknown"
            ),
            "write_allowed": self._runtime.write_allowed,
        }

    async def _async_set_item(self, enabled: bool) -> None:
        if not self._runtime.write_allowed:
            raise HomeAssistantError("当前处于全局只读模式，请在集成「配置」中关闭只读模式后再操作。")
        try:
            await self._client.async_set_panel_show_item(
                self._tid,
                self._item,
                enabled,
                wait_ack=True,
                timeout=3.0,
            )
            self._restored_on = enabled
        except (ConnectionError, TimeoutError, ValueError) as err:
            raise HomeAssistantError(f"设置 K8pro {self._attr_name} 失败：{err}") from err

    async def async_turn_on(self, **kwargs: Any) -> None:
        await self._async_set_item(True)

    async def async_turn_off(self, **kwargs: Any) -> None:
        await self._async_set_item(False)
