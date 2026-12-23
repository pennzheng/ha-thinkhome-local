"""Direct percentage sliders for the four P4DC dimmer channels."""
from __future__ import annotations

from homeassistant.components.number import NumberEntity, NumberMode
from homeassistant.config_entries import ConfigEntry
from homeassistant.const import PERCENTAGE
from homeassistant.core import HomeAssistant
from homeassistant.exceptions import HomeAssistantError
from homeassistant.helpers.entity_platform import AddEntitiesCallback

from . import ThinkHomeRuntime, get_runtime
from .const import HW_TYPE_P4DC
from .entity import ThinkHomeEntity


async def async_setup_entry(
    hass: HomeAssistant, entry: ConfigEntry, async_add_entities: AddEntitiesCallback
) -> None:
    runtime = get_runtime(hass, entry)
    created: set[str] = set()

    def add_sliders() -> None:
        for tid, term in list(runtime.terminals.items()):
            if tid in created or term.hw_type != HW_TYPE_P4DC:
                continue
            created.add(tid)
            async_add_entities([P4DCBrightness(runtime, tid, ch) for ch in range(1, 5)])

    entry.async_on_unload(runtime.client.add_listener(add_sliders))
    add_sliders()


class P4DCBrightness(ThinkHomeEntity, NumberEntity):
    """Expose the same reported brightness as the corresponding light."""

    _attr_mode = NumberMode.SLIDER
    _attr_native_min_value = 0
    _attr_native_max_value = 100
    _attr_native_step = 1
    _attr_native_unit_of_measurement = PERCENTAGE
    _attr_icon = "mdi:brightness-6"

    def __init__(self, runtime: ThinkHomeRuntime, tid: str, channel: int) -> None:
        super().__init__(runtime, tid, f"brightness_pct_{channel}")
        self._channel = channel
        self._attr_name = f"亮度 CH{channel}"

    @property
    def native_value(self) -> int | None:
        state = self._client.state.dimmers.get((self._tid, self._channel))
        return state.brightness if state else None

    async def async_set_native_value(self, value: float) -> None:
        if not self._runtime.write_allowed:
            raise HomeAssistantError("当前为全局只读模式，未调整亮度")
        if not 0 <= value <= 100:
            raise HomeAssistantError("亮度应在 0% 到 100% 之间")
        try:
            await self._client.async_set_dimmer_brightness(
                self._tid, self._channel, round(value), wait_ack=False
            )
        except (ConnectionError, TimeoutError) as err:
            raise HomeAssistantError(f"调节 {self._attr_name} 失败：{err}") from err
