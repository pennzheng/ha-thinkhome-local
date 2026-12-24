"""Live dynamic Media Player platform for P9X-YY multi-zone background music (family 0x18)."""
from __future__ import annotations

from typing import Any

from homeassistant.components.media_player import (
    MediaPlayerEntity,
    MediaPlayerEntityFeature,
    MediaPlayerState,
)
from homeassistant.config_entries import ConfigEntry
from homeassistant.core import HomeAssistant
from homeassistant.exceptions import HomeAssistantError
from homeassistant.helpers.entity_platform import AddEntitiesCallback

from . import ThinkHomeRuntime, get_runtime
from .const import HW_TYPE_P9X_YY, MUSIC_SOURCE_MAP, PX_AV_SOURCES
from .entity import ThinkHomeEntity
from .protocol import (
    MUS_OP_MUTE,
    MUS_OP_POWER,
    MUS_OP_SOURCE,
    MUS_OP_PLAY_STATE,
    MUS_OP_TRACK,
    MUS_OP_VOLUME,
    MusicZoneState,
)


class DynamicMusicManager:
    """Hot-adds background music zones when P9X-YY (0x0083) or family 0x18 reports."""

    def __init__(
        self,
        runtime: ThinkHomeRuntime,
        async_add_entities: AddEntitiesCallback,
    ) -> None:
        self._runtime = runtime
        self._async_add_entities = async_add_entities
        self._created: set[tuple[str, int]] = set()
        self._seeded: set[str] = set()

    def sync_live_entities(self) -> list[ThinkHomeMusicZone]:
        new_entities: list[ThinkHomeMusicZone] = []
        st = self._runtime.client.state

        for tid, term in list(self._runtime.terminals.items()):
            if term.hw_type == HW_TYPE_P9X_YY and tid not in self._seeded:
                self._seeded.add(tid)
                if (tid, 1) not in self._created:
                    self._created.add((tid, 1))
                    new_entities.append(ThinkHomeMusicZone(self._runtime, tid, 1))

        for tid, route in list(st.music_zones.keys()):
            if (tid, route) not in self._created:
                self._created.add((tid, route))
                new_entities.append(ThinkHomeMusicZone(self._runtime, tid, route))

        if new_entities:
            self._async_add_entities(new_entities)
        return new_entities


async def async_setup_entry(
    hass: HomeAssistant,
    entry: ConfigEntry,
    async_add_entities: AddEntitiesCallback,
) -> None:
    runtime = get_runtime(hass, entry)
    manager = DynamicMusicManager(runtime, async_add_entities)
    unsub = runtime.client.add_listener(manager.sync_live_entities)
    entry.async_on_unload(unsub)
    manager.sync_live_entities()


class ThinkHomeMusicZone(ThinkHomeEntity, MediaPlayerEntity):
    """Multi-zone Background Music controller (P9X-YY, family 0x18)."""

    _attr_supported_features = (
        MediaPlayerEntityFeature.TURN_ON
        | MediaPlayerEntityFeature.TURN_OFF
        | MediaPlayerEntityFeature.PLAY
        | MediaPlayerEntityFeature.PAUSE
        | MediaPlayerEntityFeature.STOP
        | MediaPlayerEntityFeature.PREVIOUS_TRACK
        | MediaPlayerEntityFeature.NEXT_TRACK
        | MediaPlayerEntityFeature.VOLUME_SET
        | MediaPlayerEntityFeature.VOLUME_MUTE
        | MediaPlayerEntityFeature.SELECT_SOURCE
    )

    def __init__(self, runtime: ThinkHomeRuntime, tid: str, route: int) -> None:
        super().__init__(runtime, tid, f"music_route_{route}")
        self._route = route
        self._attr_name = f"背景音乐 #{route}"

    def _mu(self) -> MusicZoneState | None:
        return self._client.state.music_zones.get((self._tid, self._route))

    def _px_class(self) -> str | None:
        return self._client.state.px_profiles.get(self._tid, {}).get("product_class")

    def _sources(self) -> dict[int, str]:
        return PX_AV_SOURCES.get(self._px_class(), MUSIC_SOURCE_MAP)

    @property
    def source_list(self) -> list[str]:
        return list(self._sources().values())

    @property
    def supported_features(self) -> MediaPlayerEntityFeature:
        kind = self._px_class()
        feature = MediaPlayerEntityFeature
        power = feature.TURN_ON | feature.TURN_OFF
        if kind == "9159":
            return power | feature.PLAY | feature.PAUSE | feature.STOP
        if kind == "9169":
            return power | feature.SELECT_SOURCE | feature.VOLUME_SET | feature.VOLUME_MUTE
        if kind == "9179":
            return power | feature.SELECT_SOURCE
        if kind == "9189":
            # Power sequencers address individual outputs, not media playback.
            return feature(0)
        return self._attr_supported_features

    def _ensure_write_allowed(self, feature: MediaPlayerEntityFeature) -> None:
        if not self._runtime.write_allowed:
            raise HomeAssistantError("当前处于全局只读模式，请在集成「配置」中关闭只读模式后再操作。")
        if not self.supported_features & feature:
            raise HomeAssistantError("当前影音设备类型不支持此操作")

    @property
    def state(self) -> MediaPlayerState | None:
        mu = self._mu()
        if mu is None:
            return None
        if mu.power_on is False:
            return MediaPlayerState.OFF
        if mu.playback_state == 1:
            return MediaPlayerState.PLAYING
        if mu.playback_state == 2:
            return MediaPlayerState.PAUSED
        return MediaPlayerState.IDLE if mu.power_on or mu.playback_state == 0 else None

    @property
    def volume_level(self) -> float | None:
        mu = self._mu()
        if mu is None or mu.volume is None:
            return None
        return round(max(0, min(100, mu.volume)) / 100.0, 2)

    @property
    def is_volume_muted(self) -> bool | None:
        mu = self._mu()
        return mu.muted if mu else None

    @property
    def source(self) -> str | None:
        mu = self._mu()
        if mu is None or mu.source is None:
            return None
        return self._sources().get(mu.source, f"Source {mu.source}")

    @property
    def media_title(self) -> str | None:
        mu = self._mu()
        return mu.track_title if mu else None

    @property
    def extra_state_attributes(self) -> dict[str, Any]:
        mu = self._mu()
        return {
            "terminal_id": self._tid,
            "route": self._route,
            "write_allowed": self._runtime.write_allowed,
            "px_class": self._px_class(),
            "play_mode": mu.play_mode if mu else None,
            "effect": mu.effect if mu else None,
            "treble": mu.treble if mu else None,
            "bass": mu.bass if mu else None,
            "online": mu.online if mu else None,
            "linkage_state": mu.linkage_state if mu else None,
        }

    async def async_turn_on(self) -> None:
        self._ensure_write_allowed(MediaPlayerEntityFeature.TURN_ON)
        await self._client.async_set_music(self._tid, self._route, MUS_OP_POWER, 1)

    async def async_turn_off(self) -> None:
        self._ensure_write_allowed(MediaPlayerEntityFeature.TURN_OFF)
        await self._client.async_set_music(self._tid, self._route, MUS_OP_POWER, 0)

    async def async_media_play(self) -> None:
        self._ensure_write_allowed(MediaPlayerEntityFeature.PLAY)
        await self._client.async_set_music(self._tid, self._route, MUS_OP_PLAY_STATE, 1)

    async def async_media_pause(self) -> None:
        self._ensure_write_allowed(MediaPlayerEntityFeature.PAUSE)
        await self._client.async_set_music(self._tid, self._route, MUS_OP_PLAY_STATE, 2)

    async def async_media_stop(self) -> None:
        self._ensure_write_allowed(MediaPlayerEntityFeature.STOP)
        await self._client.async_set_music(self._tid, self._route, MUS_OP_PLAY_STATE, 0)

    async def async_media_previous_track(self) -> None:
        self._ensure_write_allowed(MediaPlayerEntityFeature.PREVIOUS_TRACK)
        await self._client.async_set_music(self._tid, self._route, MUS_OP_TRACK, 0)

    async def async_media_next_track(self) -> None:
        self._ensure_write_allowed(MediaPlayerEntityFeature.NEXT_TRACK)
        await self._client.async_set_music(self._tid, self._route, MUS_OP_TRACK, 1)

    async def async_set_volume_level(self, volume: float) -> None:
        self._ensure_write_allowed(MediaPlayerEntityFeature.VOLUME_SET)
        pct = max(0, min(100, int(round(volume * 100))))
        await self._client.async_set_music(self._tid, self._route, MUS_OP_VOLUME, pct)

    async def async_mute_volume(self, mute: bool) -> None:
        self._ensure_write_allowed(MediaPlayerEntityFeature.VOLUME_MUTE)
        await self._client.async_set_music(self._tid, self._route, MUS_OP_MUTE, 1 if mute else 0)

    async def async_select_source(self, source: str) -> None:
        self._ensure_write_allowed(MediaPlayerEntityFeature.SELECT_SOURCE)
        src_id = next((k for k, v in self._sources().items() if v == source), None)
        if src_id is None:
            raise HomeAssistantError(f"不支持的音源：{source}")
        await self._client.async_set_music(self._tid, self._route, MUS_OP_SOURCE, src_id)

    async def async_set_relative_volume(self, delta: int) -> None:
        if not self._runtime.write_allowed:
            raise HomeAssistantError("当前处于全局只读模式，请在集成「配置」中关闭只读模式后再操作。")
        await self._client.async_set_music_relative_volume(self._tid, self._route, int(delta))

    async def async_set_tone(
        self,
        *,
        treble: int | None = None,
        bass: int | None = None,
        effect: int | None = None,
        play_mode: int | None = None,
    ) -> None:
        if not self._runtime.write_allowed:
            raise HomeAssistantError("当前处于全局只读模式，请在集成「配置」中关闭只读模式后再操作。")
        await self._client.async_set_music_tone(
            self._tid,
            self._route,
            treble=treble,
            bass=bass,
            effect=effect,
            play_mode=play_mode,
        )
