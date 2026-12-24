"""Live dynamic Light platform for ThinkHome P8C, Dimmer/CCT (0x12), and RGBW (0x19) lights.

100% backward compatible with v0.4.3 unique_ids (`ch{n}` for 0x11 lights),
while hot-adding Dimmer/CCT (`dim_{n}`) and RGBW (`rgbw_{route}`) entities dynamically.
"""
from __future__ import annotations

from typing import Any

from homeassistant.components.light import (
    ATTR_BRIGHTNESS,
    ATTR_COLOR_TEMP_KELVIN,
    ATTR_RGB_COLOR,
    ColorMode,
    LightEntity,
)
from homeassistant.config_entries import ConfigEntry
from homeassistant.core import HomeAssistant
from homeassistant.exceptions import HomeAssistantError
from homeassistant.helpers.entity import EntityCategory
from homeassistant.helpers.entity_platform import AddEntitiesCallback
from homeassistant.helpers.restore_state import RestoreEntity

from . import ThinkHomeRuntime, get_runtime
from .const import (
    BREAKER_HW_TYPES,
    DIMMER_HW_TYPES,
    HW_TYPE_DIMMER_CCT,
    HW_TYPE_P4DC,
    HW_TYPE_P8C,
    HW_TYPE_RELAY_8CH_A,
    HW_TYPE_RGBW_2CH,
    PANEL_HW_TYPES,
    PANEL_OP_BG_COLOR,
    PANEL_OP_IND_COLOR,
)
from .entity import ThinkHomeEntity
from .protocol import DIM_GROUP_MAX_KELVIN, DIM_GROUP_MIN_KELVIN, DimmerState, RGBWState, panel_rgb_8to7


class DynamicLightManager:
    """Hot-adds relay lights, dimmers/CCT, and RGBW lights as P9S discovers them."""

    def __init__(
        self,
        runtime: ThinkHomeRuntime,
        async_add_entities: AddEntitiesCallback,
    ) -> None:
        self._runtime = runtime
        self._async_add_entities = async_add_entities
        self._created: set[tuple[str, int]] = set()
        self._group_created: set[tuple[str, int]] = set()
        self._dimmer_created: set[tuple[str, int]] = set()
        self._rgbw_created: set[tuple[str, int]] = set()
        self._panel_lights_created = False

    def sync_live_entities(self) -> list[LightEntity]:
        new_entities: list[LightEntity] = []
        st = self._runtime.client.state

        for tid, term in list(self._runtime.terminals.items()):
            # 1. Relay / ON-OFF lights (0x11)
            if term.hw_type in (HW_TYPE_P8C, HW_TYPE_RELAY_8CH_A):
                for ch in range(1, 9):
                    key = (tid, ch)
                    if key not in self._created:
                        self._created.add(key)
                        new_entities.append(ThinkHomeLight(self._runtime, tid, ch))
            elif (
                term.hw_type != HW_TYPE_P4DC
                and term.hw_type not in BREAKER_HW_TYPES
                and len(term.switch_channels) > 1
            ):
                for ch in sorted(term.switch_channels):
                    key = (tid, ch)
                    if key not in self._created:
                        self._created.add(key)
                        new_entities.append(ThinkHomeLight(self._runtime, tid, ch))

            # Seed fixed channels on the hardware report, even before the first brightness poll.
            if term.hw_type in DIMMER_HW_TYPES and term.profile is not None:
                for ch in range(1, term.profile.channels + 1):
                    if (tid, ch) not in self._dimmer_created:
                        self._dimmer_created.add((tid, ch))
                        new_entities.append(
                            ThinkHomeDimmerLight(
                                self._runtime, tid, ch, supports_cct=term.hw_type == HW_TYPE_DIMMER_CCT
                            )
                        )

            # 3. Seed known RGBW hardware routes (0x19 / 0x000D)
            if term.hw_type == HW_TYPE_RGBW_2CH:
                for rt in (1, 2):
                    if (tid, rt) not in self._rgbw_created:
                        self._rgbw_created.add((tid, rt))
                        new_entities.append(ThinkHomeRGBWLight(self._runtime, tid, rt))

        # Live-reported 0x12 dimmers (DALI / unknown hw_type)
        for (tid, ch), dm in list(st.dimmers.items()):
            if (tid, ch) not in self._dimmer_created:
                self._dimmer_created.add((tid, ch))
                term = self._runtime.terminals.get(tid)
                supports_cct = dm.cct_kelvin is not None or (
                    term is not None and term.hw_type in DIMMER_HW_TYPES and term.hw_type != HW_TYPE_P4DC
                )
                new_entities.append(ThinkHomeDimmerLight(self._runtime, tid, ch, supports_cct=supports_cct))

        for key, group in st.dimmer_groups.items():
            if group.confirmed and key not in self._group_created:
                self._group_created.add(key)
                new_entities.append(ThinkHomeDimmerGroupLight(self._runtime, *key))

        # Live-reported 0x19 RGBW lights
        for tid, rt in list(st.rgbws.keys()):
            if (tid, rt) not in self._rgbw_created:
                self._rgbw_created.add((tid, rt))
                new_entities.append(ThinkHomeRGBWLight(self._runtime, tid, rt))

        # 4. Global K8pro panel backlight & indicator RGB config lights (0x62 op=0xA4/0xA5)
        if not self._panel_lights_created:
            has_panel = (
                st.panel_global.bg_rgb is not None
                or st.panel_global.ind_rgb is not None
                or bool(st.panel_displays)
                or any(t.hw_type in PANEL_HW_TYPES for t in self._runtime.terminals.values())
            )
            if has_panel:
                self._panel_lights_created = True
                new_entities.append(
                    ThinkHomePanelColorLight(
                        self._runtime,
                        PANEL_OP_BG_COLOR,
                        "panel_bg_color",
                        "面板背光颜色",
                        default_rgb=(255, 255, 255),
                        icon="mdi:palette-outline",
                    )
                )
                new_entities.append(
                    ThinkHomePanelColorLight(
                        self._runtime,
                        PANEL_OP_IND_COLOR,
                        "panel_ind_color",
                        "面板指示灯颜色",
                        default_rgb=(0, 255, 0),
                        icon="mdi:led-on",
                    )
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
    manager = DynamicLightManager(runtime, async_add_entities)
    unsub = runtime.client.add_listener(manager.sync_live_entities)
    entry.async_on_unload(unsub)
    manager.sync_live_entities()


class ThinkHomeLight(ThinkHomeEntity, LightEntity):
    """Single-channel ON/OFF light controlled via P9S CMD 0x10 / verified by CMD 0x90."""

    _attr_color_mode = ColorMode.ONOFF
    _attr_supported_color_modes = {ColorMode.ONOFF}

    def __init__(self, runtime: ThinkHomeRuntime, tid: str, channel: int) -> None:
        super().__init__(runtime, tid, f"ch{channel}")
        self._channel = channel
        self._attr_name = f"灯控 CH{channel}"

    @property
    def available(self) -> bool:
        return super().available and (self._tid, self._channel) not in self._client.state.offline_relays

    @property
    def is_on(self) -> bool | None:
        return self._client.state.switches.get((self._tid, self._channel))

    @property
    def extra_state_attributes(self) -> dict[str, Any]:
        term = self._client.state.discovered_terminals.get(self._tid)
        return {
            "terminal_id": self._tid,
            "channel": self._channel,
            "physical_num": term.physical_num if term else None,
            "write_allowed": self._runtime.write_allowed,
        }

    async def _async_set_state(self, on: bool) -> None:
        if not self._runtime.write_allowed:
            raise HomeAssistantError("当前处于全局只读模式，请在集成「配置」中关闭只读模式后再操作。")
        try:
            await self._client.async_set_switch(
                self._tid,
                self._channel,
                on,
                wait_ack=True,
                timeout=3.5,
            )
        except (ConnectionError, TimeoutError) as err:
            raise HomeAssistantError(f"控制 {self._attr_name} 失败：{err}") from err

    async def async_turn_on(self, **kwargs: Any) -> None:
        await self._async_set_state(True)

    async def async_turn_off(self, **kwargs: Any) -> None:
        await self._async_set_state(False)


class ThinkHomeDimmerGroupLight(ThinkHomeEntity, LightEntity):
    """Native 0x12 groups address a group ID, never the individual channel."""

    _attr_min_color_temp_kelvin = DIM_GROUP_MIN_KELVIN
    _attr_max_color_temp_kelvin = DIM_GROUP_MAX_KELVIN

    def __init__(self, runtime: ThinkHomeRuntime, tid: str, group: int) -> None:
        super().__init__(runtime, tid, f"dim_group_{group}")
        self._group_id = group
        self._group = self._client.state.dimmer_groups[tid, group]
        self._attr_name = f"调光组 #{group}"

    @property
    def is_on(self) -> bool | None:
        return self._group.on

    @property
    def brightness(self) -> int | None:
        pct = self._group.brightness
        return round(pct * 255 / 100) if pct is not None else None

    @property
    def color_temp_kelvin(self) -> int | None:
        return self._group.cct_kelvin

    @property
    def color_mode(self) -> ColorMode:
        return ColorMode.COLOR_TEMP if self.color_temp_kelvin is not None else ColorMode.BRIGHTNESS

    @property
    def supported_color_modes(self) -> set[ColorMode]:
        return {self.color_mode}

    async def _send(self, kind: str, value: int) -> None:
        if not self._runtime.write_allowed:
            raise HomeAssistantError("当前处于全局只读模式，无法控制调光组。")
        try:
            await self._client.async_set_dimmer_group(self._tid, self._group_id, kind, value, wait_ack=False)
        except (OSError, ValueError) as err:
            raise HomeAssistantError(f"控制 {self._attr_name} 失败：{err}") from err

    async def async_turn_on(self, **kwargs: Any) -> None:
        brightness = kwargs.get(ATTR_BRIGHTNESS)
        cct = kwargs.get(ATTR_COLOR_TEMP_KELVIN)
        if brightness == 0:
            await self.async_turn_off()
            return
        if cct is not None and (
            self.color_temp_kelvin is None or not DIM_GROUP_MIN_KELVIN <= cct <= DIM_GROUP_MAX_KELVIN
        ):
            raise HomeAssistantError("调光组未回报有效色温或指定色温超出范围。")
        if brightness is not None:
            await self._send("brightness", max(1, min(100, round(brightness * 100 / 255))))
        elif cct is None or not self.is_on:
            await self._send("brightness", self._group.last_nonzero_pct or 20)
        if cct is not None:
            await self._send("cct", int(cct))

    async def async_turn_off(self, **kwargs: Any) -> None:
        await self._send("brightness", 0xFF)


class ThinkHomeDimmerLight(ThinkHomeEntity, LightEntity):
    """Dimmable / CCT / DALI light (family 0x12)."""

    _attr_min_color_temp_kelvin = 2700
    _attr_max_color_temp_kelvin = 6500

    def __init__(
        self, runtime: ThinkHomeRuntime, tid: str, channel: int, *, supports_cct: bool = True
    ) -> None:
        super().__init__(runtime, tid, f"dim_{channel}")
        self._channel = channel
        self._supports_cct = supports_cct
        self._attr_name = f"调光灯 CH{channel}"
        if supports_cct:
            self._attr_supported_color_modes = {ColorMode.COLOR_TEMP}
            self._attr_color_mode = ColorMode.COLOR_TEMP
        else:
            self._attr_supported_color_modes = {ColorMode.BRIGHTNESS}
            self._attr_color_mode = ColorMode.BRIGHTNESS

    def _dimmer(self) -> DimmerState | None:
        return self._client.state.dimmers.get((self._tid, self._channel))

    @property
    def is_on(self) -> bool | None:
        dm = self._dimmer()
        return dm.on if dm else None

    @property
    def brightness(self) -> int | None:
        dm = self._dimmer()
        if dm is None or dm.brightness is None:
            return None
        return max(0, min(255, int(round(dm.brightness * 255 / 100))))

    @property
    def color_temp_kelvin(self) -> int | None:
        dm = self._dimmer()
        return dm.cct_kelvin if dm else None

    @property
    def extra_state_attributes(self) -> dict[str, Any]:
        dm = self._dimmer()
        return {
            "terminal_id": self._tid,
            "channel": self._channel,
            "brightness_pct": dm.brightness if dm else None,
            "online_flag": dm.online if dm else None,
            "overload": dm.overload if dm else None,
            "raw_mode": dm.mode if dm else None,
            "cct_kelvin": dm.cct_kelvin if dm else None,
            "write_allowed": self._runtime.write_allowed,
        }

    async def async_turn_on(self, **kwargs: Any) -> None:
        if not self._runtime.write_allowed:
            raise HomeAssistantError("当前处于全局只读模式，请在集成「配置」中关闭只读模式后再操作。")
        try:
            bri_255 = kwargs.get(ATTR_BRIGHTNESS)
            cct = kwargs.get(ATTR_COLOR_TEMP_KELVIN)
            term = self._runtime.terminals.get(self._tid)
            is_p4dc = term is not None and term.hw_type == HW_TYPE_P4DC
            if is_p4dc and cct is not None:
                raise HomeAssistantError("P4DC 只支持亮度调节，无法设置色温")
            if bri_255 is not None:
                pct = max(1, min(100, int(round(float(bri_255) * 100 / 255))))
                if bri_255 == 0:
                    pct = 0
                await self._client.async_set_dimmer_brightness(self._tid, self._channel, pct, wait_ack=False)
            elif cct is None:
                # FF is the host's explicit off command. Restore an actual
                # percentage, retaining P4DC's existing first-use default.
                dm = self._dimmer()
                level = dm.last_nonzero_pct if dm and dm.last_nonzero_pct else (100 if is_p4dc else 20)
                await self._client.async_set_dimmer_brightness(self._tid, self._channel, level, wait_ack=False)
            if cct is not None:
                await self._client.async_set_dimmer_cct(self._tid, self._channel, int(cct), wait_ack=False)
        except ConnectionError as err:
            raise HomeAssistantError(f"控制 {self._attr_name} 失败：{err}") from err

    async def async_turn_off(self, **kwargs: Any) -> None:
        if not self._runtime.write_allowed:
            raise HomeAssistantError("当前处于全局只读模式，请在集成「配置」中关闭只读模式后再操作。")
        try:
            await self._client.async_set_dimmer_brightness(self._tid, self._channel, 0, wait_ack=False)
        except ConnectionError as err:
            raise HomeAssistantError(f"关闭 {self._attr_name} 失败：{err}") from err


class ThinkHomeRGBWLight(ThinkHomeEntity, LightEntity):
    """RGBW / Color Light controller (family 0x19, FUN_080258d4)."""

    _attr_min_color_temp_kelvin = 2700
    _attr_max_color_temp_kelvin = 6500
    _attr_supported_color_modes = {ColorMode.RGB, ColorMode.COLOR_TEMP}
    _attr_color_mode = ColorMode.RGB

    def __init__(self, runtime: ThinkHomeRuntime, tid: str, route: int) -> None:
        super().__init__(runtime, tid, f"rgbw_{route}")
        self._route = route
        self._attr_name = f"彩光灯带 #{route}"

    def _rgbw(self) -> RGBWState | None:
        return self._client.state.rgbws.get((self._tid, self._route))

    @property
    def is_on(self) -> bool | None:
        rg = self._rgbw()
        return rg.on if rg else None

    @property
    def brightness(self) -> int | None:
        rg = self._rgbw()
        if rg is None or rg.brightness is None:
            return None
        return max(0, min(255, int(round(rg.brightness * 255 / 100))))

    @property
    def rgb_color(self) -> tuple[int, int, int] | None:
        rg = self._rgbw()
        return (rg.r, rg.g, rg.b) if rg else None

    @property
    def color_temp_kelvin(self) -> int | None:
        rg = self._rgbw()
        return rg.cct_kelvin if rg else None

    @property
    def extra_state_attributes(self) -> dict[str, Any]:
        rg = self._rgbw()
        return {
            "terminal_id": self._tid,
            "route": self._route,
            "write_allowed": self._runtime.write_allowed,
            "mode": rg.mode if rg else None,
        }

    async def async_turn_on(self, **kwargs: Any) -> None:
        if not self._runtime.write_allowed:
            raise HomeAssistantError("当前处于全局只读模式，请在集成「配置」中关闭只读模式后再操作。")
        try:
            rgb = kwargs.get(ATTR_RGB_COLOR)
            bri_255 = kwargs.get(ATTR_BRIGHTNESS)
            cct = kwargs.get(ATTR_COLOR_TEMP_KELVIN)
            if rgb is not None and len(rgb) == 3:
                await self._client.async_set_rgbw_rgb(self._tid, self._route, int(rgb[0]), int(rgb[1]), int(rgb[2]))
            if cct is not None:
                await self._client.async_set_rgbw_cct(self._tid, self._route, int(cct))
            if bri_255 is not None:
                pct = max(0, min(100, int(round(float(bri_255) * 100 / 255))))
                await self._client.async_set_rgbw_brightness(self._tid, self._route, pct)
            elif rgb is None and cct is None:
                # Application treats 03 00 00 FF as OFF; never send it to turn on.
                rg = self._rgbw()
                pct = (rg.last_nonzero_pct if rg and rg.last_nonzero_pct else None) or (
                    100 if rg is None or rg.brightness in (None, 0) else rg.brightness
                )
                await self._client.async_set_rgbw_brightness(self._tid, self._route, pct)
        except ConnectionError as err:
            raise HomeAssistantError(f"控制 {self._attr_name} 失败：{err}") from err

    async def async_turn_off(self, **kwargs: Any) -> None:
        if not self._runtime.write_allowed:
            raise HomeAssistantError("当前处于全局只读模式，请在集成「配置」中关闭只读模式后再操作。")
        try:
            await self._client.async_set_rgbw_brightness(self._tid, self._route, 0)
        except ConnectionError as err:
            raise HomeAssistantError(f"关闭 {self._attr_name} 失败：{err}") from err


class ThinkHomePanelColorLight(ThinkHomeEntity, RestoreEntity, LightEntity):
    """Global K8pro wall-panel backlight (0xA4) / indicator (0xA5) RGB config light."""

    _attr_entity_category = EntityCategory.CONFIG
    _attr_supported_color_modes = {ColorMode.RGB}
    _attr_color_mode = ColorMode.RGB

    def __init__(
        self,
        runtime: ThinkHomeRuntime,
        op: int,
        unique_suffix: str,
        name: str,
        *,
        default_rgb: tuple[int, int, int],
        icon: str,
    ) -> None:
        super().__init__(runtime, runtime.coord_id, unique_suffix, is_gateway=True)
        self._op = op
        self._default_rgb = default_rgb
        self._attr_name = name
        self._attr_icon = icon
        self._restored_rgb: tuple[int, int, int] | None = None
        self._last_nonzero_rgb: tuple[int, int, int] = default_rgb

    async def async_added_to_hass(self) -> None:
        await super().async_added_to_hass()
        if self._live_rgb() is None:
            last = await self.async_get_last_state()
            if last is not None:
                rgb_attr = (last.attributes or {}).get("rgb_color")
                if isinstance(rgb_attr, (list, tuple)) and len(rgb_attr) == 3:
                    restored = (int(rgb_attr[0]), int(rgb_attr[1]), int(rgb_attr[2]))
                    self._restored_rgb = restored
                    if any(c > 0 for c in restored):
                        self._last_nonzero_rgb = restored

    def _live_rgb(self) -> tuple[int, int, int] | None:
        pg = self._client.state.panel_global
        return pg.bg_rgb if self._op == PANEL_OP_BG_COLOR else pg.ind_rgb

    @property
    def rgb_color(self) -> tuple[int, int, int] | None:
        live = self._live_rgb()
        if live is not None:
            if any(c > 0 for c in live):
                self._last_nonzero_rgb = live
            return live
        return self._restored_rgb

    @property
    def is_on(self) -> bool | None:
        rgb = self.rgb_color
        if rgb is None:
            return None
        return any(c > 0 for c in rgb)

    @property
    def extra_state_attributes(self) -> dict[str, Any]:
        pg = self._client.state.panel_global
        rgb7 = pg.bg_rgb7 if self._op == PANEL_OP_BG_COLOR else pg.ind_rgb7
        if rgb7 is None and self._restored_rgb is not None:
            rgb7 = panel_rgb_8to7(*self._restored_rgb)
        return {
            "coord_id": self._client.state.coord_id,
            "panel_op": f"0x{self._op:02X}",
            "rgb_7bit": list(rgb7) if rgb7 is not None else None,
            "write_allowed": self._runtime.write_allowed,
        }

    async def async_turn_on(self, **kwargs: Any) -> None:
        if not self._runtime.write_allowed:
            raise HomeAssistantError("当前处于全局只读模式，请在集成「配置」中关闭只读模式后再操作。")
        rgb = kwargs.get(ATTR_RGB_COLOR)
        if rgb is not None and len(rgb) == 3:
            target = (int(rgb[0]), int(rgb[1]), int(rgb[2]))
        else:
            cur = self.rgb_color
            target = cur if (cur is not None and any(c > 0 for c in cur)) else self._last_nonzero_rgb
        try:
            await self._client.async_set_panel_color(self._op, target[0], target[1], target[2], wait_ack=False)
            self._restored_rgb = target
            if any(c > 0 for c in target):
                self._last_nonzero_rgb = target
        except (ConnectionError, TimeoutError, ValueError) as err:
            raise HomeAssistantError(f"设置 {self._attr_name} 失败：{err}") from err

    async def async_turn_off(self, **kwargs: Any) -> None:
        if not self._runtime.write_allowed:
            raise HomeAssistantError("当前处于全局只读模式，请在集成「配置」中关闭只读模式后再操作。")
        try:
            await self._client.async_set_panel_color(self._op, 0, 0, 0, wait_ack=False)
            self._restored_rgb = (0, 0, 0)
        except (ConnectionError, TimeoutError, ValueError) as err:
            raise HomeAssistantError(f"关闭 {self._attr_name} 失败：{err}") from err
