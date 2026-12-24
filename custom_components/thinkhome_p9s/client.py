"""Pure-Python asyncio client for ThinkHome P9S local TCP 3030 control.

Live dynamic discovery architecture (zero snapshotted device lists):
  - On every connection, opens RAM discovery flag *0x200001C6 (CMD 0xFE 0x11)
    around CMD 0x05(0x01) so P9S dynamically reports every online RS-485 device
    via CMD 0x09 -> auto-bound via CMD 0x0A -> identified via CMD 0x07 sub5.
  - Non-blocking background timer closes CMD 0xFE 0x10 after the ~32s F0 sweep
    while already-bound devices are immediately controllable in real time.
  - Automatic DHCP IP self-healing matched strictly by `expected_coord_id`.
"""
from __future__ import annotations

import asyncio
from collections import deque
from dataclasses import dataclass
from datetime import datetime
from decimal import Decimal, InvalidOperation
import logging
from time import monotonic
from typing import Awaitable, Callable, Sequence

from .ac_scan import ACScan
from .const import (
    AC_SCAN_WINDOW_SECONDS,
    CONTROL_HEARTBEAT_LIMIT,
    CONTROL_READY_TIMEOUT,
    CURTAIN_VAL_CLOSE,
    CURTAIN_VAL_OPEN,
    CURTAIN_VAL_STOP,
    DEFAULT_DISCOVERY_WINDOW_SECONDS,
    HW_TYPE_P4DC,
    HW_TYPE_P9S,
    NAME_TO_PANEL_CLIMATE_TYPE,
    PANEL_BIND_OP_BIND,
    PANEL_BIND_OP_CANCEL_LEARN,
    PANEL_BIND_OP_UNBIND,
    PANEL_BIND_SUB_LED,
    PANEL_CURTAIN_ACTION_OPEN,
    PANEL_GESTURE_SINGLE,
    PANEL_HW_TYPES,
    PANEL_OP_BG_COLOR,
    PANEL_OP_NIGHT_MODE,
    PANEL_OP_SHOW_ITEM,
    PANEL_TARGET_CURTAIN,
    PANEL_TARGET_HA_EVENT,
    PANEL_TARGET_LOCAL_SCENE,
    PANEL_TARGET_SWITCH,
)
from .discovery import (
    ConnectionFactory,
    DiscoveredGateway,
    _default_open_connection,
    async_find_gateway_by_coord_id,
    async_probe_p9s,
    subnet_prefix_from_ip,
)
from .protocol import (
    AC_OP_FAN,
    AC_OP_MODE,
    AC_OP_PANEL_LOCK,
    AC_OP_POWER,
    AC_OP_TARGET_TEMP,
    AC_OP_WIND_DIR,
    CURTAIN_OP_POSITION,
    CURTAIN_OP_TILT,
    DIM_OP_BRIGHTNESS,
    DIM_OP_CCT,
    DIM_OP_GROUP_BRIGHTNESS,
    DIM_OP_GROUP_CCT,
    FA_OP_ONLINE,
    FA_OP_POWER,
    FA_OP_SUPPLY_FAN,
    F1LockState,
    FLOOR_OP_MODE,
    FLOOR_OP_ONLINE,
    FLOOR_OP_PANEL_LOCK,
    FLOOR_OP_POWER,
    FLOOR_OP_TARGET_TEMP,
    Frame5A,
    KSwitchBinding,
    LOCK_OP_POWER,
    MUS_OP_BASS,
    MUS_OP_EFFECT,
    MUS_OP_PLAY_MODE,
    MUS_OP_REMOTE,
    MUS_OP_TREBLE,
    P9SStateStore,
    PanelKeyBinding,
    RGBW_OP_BRIGHTNESS,
    RGBW_OP_MODE,
    RGBW_OP_RGB,
    RGBW_OP_TWO_BYTE,
    StreamParser5A,
    build_cmd02_challenge,
    build_cmd05_login_ok,
    build_cmd08_time_sync,
    build_cmd0a_bind,
    build_cmd10_ac,
    build_cmd10_color_period,
    build_cmd10_curtain,
    build_cmd10_curtain_config,
    build_cmd10_curtain_function,
    build_cmd10_curtain_legacy,
    build_cmd10_dimmer,
    build_cmd10_dimmer_config,
    build_cmd10_dimmer_group,
    build_cmd10_f1_lock,
    build_cmd10_floor_heat,
    build_cmd10_fresh_air,
    build_cmd10_ir_key,
    build_cmd10_keypad_scene,
    build_cmd10_kswitch_setting,
    build_cmd10_kswitch_state,
    build_cmd10_legacy_lock,
    build_cmd10_local_pattern,
    build_cmd10_music,
    build_cmd10_music_tcon,
    build_cmd10_panel_color,
    build_cmd10_panel_key_bind,
    build_cmd10_panel_key_learn_cancel,
    build_cmd10_panel_key_learn_start,
    build_cmd10_panel_key_led,
    build_cmd10_panel_key_unbind,
    build_cmd10_panel_night_mode,
    build_cmd10_panel_show_item,
    build_cmd10_power_detection_cfg,
    build_cmd10_power_detection_power,
    build_cmd10_quantify_sensor_cfg,
    build_cmd10_query,
    build_cmd10_raw,
    build_cmd10_rgbw,
    build_cmd10_single_power,
    build_cmd10_system_base_setting,
    build_cmd10_trigger_sensor_cfg,
    build_cmd10_wall_switch,
    build_ebrain_heartbeat_ack,
    normalize_tid,
    panasonic_ir_route_key,
    build_cmd16_heartbeat_ack,
    build_cmdfe_discovery,
    panel_rgb_7to8,
    panel_rgb_8to7,
)

_LOGGER = logging.getLogger(__name__)

StateCallback = Callable[[], None]
EventCallback = Callable[[dict], None]
HostChangedCallback = Callable[[str], None]
RediscoverFn = Callable[[str, str | None, int], Awaitable[DiscoveredGateway | None]]

__all__ = ["P9SClient", "StateCallback", "EventCallback", "HostChangedCallback", "async_probe_p9s"]


class _WrongGatewayError(ConnectionError):
    """Raised when the IP now hosts a different P9S coord_id (DHCP IP swap)."""


@dataclass
class _HeartbeatSession:
    """Timing only. A completed local write does not prove gateway receipt."""

    started: float
    mode: str = "normal"
    ready: float | None = None
    received: int = 0
    ignored: int = 0
    normal_writes: int = 0
    short_writes: int = 0
    cmd06_writes: int = 0
    last_ac_status: float | None = None
    first_beat: float | None = None
    last_beat: float | None = None
    last_rx: float | None = None
    closed_discovery: float | None = None
    last_clock: float | None = None
    max_write_ms: float = 0.0
    outcome: str = "connected"

    def third_beat_timeout(self) -> bool:
        """Match the observed 20s, 40s, ~65s pattern followed by silence."""
        return (
            self.outcome == "read_timeout"
            and self.ready is not None and self.closed_discovery is not None
            and self.last_clock is None and not self.ignored
            and self.received == 3
            and (self.mode, self.normal_writes, self.short_writes, self.cmd06_writes)
            in (("normal", 3, 0, 0), ("trial", 0, 3, 0))
            and self.first_beat is not None and self.last_beat is not None
            and 50 <= self.last_beat - self.ready <= 90
            and self.last_beat - self.first_beat >= 35
            and self.last_beat >= self.closed_discovery
            and self.last_rx is not None and self.last_rx - self.last_beat <= 5
        )

    def sustained_replies(self) -> bool:
        """Require ongoing heartbeats beyond the usual ~113s timeout."""
        return (
            self.ready is not None and max(self.short_writes, self.cmd06_writes) >= 6
            and self.first_beat is not None and self.last_beat is not None
            and self.last_beat - self.ready >= 120
            and self.last_beat - self.first_beat >= 90
        )

    def snapshot(self) -> dict:
        def offset(ts: float | None) -> float | None:
            return round(ts - self.started, 3) if ts is not None else None

        return {
            "result": self.outcome,
            "initial_mode": self.mode,
            "duration_s": offset(monotonic()),
            "ready_s": offset(self.ready),
            "heartbeat_rx": self.received,
            "unmatched_heartbeats": self.ignored,
            "normal_writes": self.normal_writes,
            "short_writes": self.short_writes,
            "cmd06_writes": self.cmd06_writes,
            "cmd06_format": "ebrain_8byte",
            "last_ac_status_s": offset(self.last_ac_status),
            "last_heartbeat_s": offset(self.last_beat),
            "last_rx_s": offset(self.last_rx),
            "discovery_closed_s": offset(self.closed_discovery),
            "last_clock_write_s": offset(self.last_clock),
            "max_ack_write_ms": round(self.max_write_ms, 2),
        }


# KSwitchAct.PanelStateSync keys, indexed by the target report operation.
_PANEL_FEEDBACK = {
    "ac_zone": (0, {0x01: 16, AC_OP_POWER: 17, AC_OP_MODE: 18, AC_OP_FAN: 19, AC_OP_TARGET_TEMP: 20}),
    "floor_zone": (1, {FLOOR_OP_ONLINE: 32, FLOOR_OP_POWER: 33, FLOOR_OP_TARGET_TEMP: 34}),
    "fresh_air": (2, {FA_OP_ONLINE: 48, FA_OP_POWER: 49, FA_OP_SUPPLY_FAN: 50}),
}


class P9SClient:
    """Persistent asyncio connection manager for ThinkHome P9S (:3030)."""

    def __init__(
        self,
        host: str,
        port: int = 3030,
        *,
        bind_terminals: Sequence[str] = (),
        expected_coord_id: str | None = None,
        subnet_prefix: str | None = None,
        on_host_changed: HostChangedCallback | None = None,
        read_timeout: float = 48.0,
        reconnect_delays: tuple[float, ...] = (3.0, 3.0, 5.0, 10.0),
        post_login_wait: float = 0.45,
        bind_interval: float = 0.15,
        discovery_window: float = DEFAULT_DISCOVERY_WINDOW_SECONDS,
        rediscover_after_failures: int = 4,
        rediscover_cooldown: float = 60.0,
        learned_short_heartbeat: bool = False,
        control_allowed: Callable[[], bool] | None = None,
        owns_terminal: Callable[[str], bool] | None = None,
        local_now: Callable[[], datetime] = datetime.now,
        connection_factory: ConnectionFactory = _default_open_connection,
        rediscover_fn: RediscoverFn | None = None,
    ) -> None:
        self.host = host
        self.port = port
        self._bind_terminals: list[str] = [normalize_tid(t) for t in bind_terminals]
        self.expected_coord_id = expected_coord_id.upper() if expected_coord_id else None
        self.subnet_prefix = subnet_prefix or subnet_prefix_from_ip(host)
        self._on_host_changed = on_host_changed
        self.read_timeout = read_timeout
        self.reconnect_delays = reconnect_delays
        self.post_login_wait = post_login_wait
        self.bind_interval = bind_interval
        self.discovery_window = max(0.0, discovery_window)
        self.rediscover_after_failures = max(1, rediscover_after_failures)
        self.rediscover_cooldown = max(0.0, rediscover_cooldown)
        self._heartbeat_mode = "short" if learned_short_heartbeat else "normal"
        self._heartbeat_stalls = 0
        self._heartbeat_retry_after = 0.0
        self._hb_session: _HeartbeatSession | None = None
        self._hb_history: deque[dict] = deque(maxlen=16)
        self._control_allowed = control_allowed
        self._owns_terminal = owns_terminal
        self._panel_reports: dict[int, int] = {}
        self._local_now = local_now
        self._connection_factory = connection_factory
        self._rediscover_fn = rediscover_fn

        self.state = P9SStateStore()
        self.ip_migration_count = 0
        self._callbacks: set[StateCallback] = set()
        self._event_callbacks: set[EventCallback] = set()
        self._task: asyncio.Task[None] | None = None
        self._stop_event = asyncio.Event()
        self._ready_event = asyncio.Event()
        self._last_heartbeat: float | None = None
        self._last_live_signal: float | None = None
        self._reconnect_for_control = False
        self.control_reconnects = 0
        self._tx_lock = asyncio.Lock()
        self._mapping_pending: dict[
            tuple[str, int, int], tuple[KSwitchBinding, bool, asyncio.Future[bool]]
        ] = {}
        # One staging buffer per gateway, shared by every local scene number.
        self._pattern_lock = asyncio.Lock()
        self._pattern_ack: tuple[str, int, int, int, asyncio.Future[bool]] | None = None
        self._writer: asyncio.StreamWriter | None = None
        self._session_bound: set[str] = set()
        self._bind_locks: dict[str, asyncio.Lock] = {}
        self._session_was_ready = False
        self._in_discovery_window = False
        self._clock_sync_pending = False
        self._ac_scan_pending = False
        self._ac_refresh_timer: asyncio.TimerHandle | None = None
        self.ac_scan: ACScan | None = None
        self._last_rediscover_ts: float = -1e9
        self._pairing: set[tuple[str, int]] = set()
        # (ev_type, tid, route, op) -> list of pending (expected_val, Future[bool])
        self._pending_cmd_acks: dict[
            tuple[str, str, int, int], list[tuple[int, asyncio.Future[bool]]]
        ] = {}

    @property
    def bind_terminals(self) -> tuple[str, ...]:
        return tuple(self._bind_terminals)

    def heartbeat_diagnostics(self) -> dict:
        return {
            "short_heartbeat": self._heartbeat_mode in ("trial", "short"),
            "mode": self._heartbeat_mode,
            "consecutive_stalls": self._heartbeat_stalls,
            "cooldown_s": round(max(0.0, self._heartbeat_retry_after - monotonic()), 1),
            "current": self._hb_session.snapshot() if self._hb_session else None,
            "recent": list(self._hb_history),
        }

    def _set_heartbeat_mode(self, mode: str) -> None:
        previous = self._heartbeat_mode
        self._heartbeat_mode = mode
        self._heartbeat_stalls = 0
        _LOGGER.info("P9S heartbeat reply host=%s: %s -> %s", self.host, previous, mode)
        if (previous == "short") != (mode == "short"):
            self._emit_event({"type": "heartbeat_preference", "short": mode == "short"})

    def _finish_heartbeat_session(self, session: _HeartbeatSession) -> None:
        """Change wire format only on a natural reconnect, never send a probe."""
        if self._heartbeat_mode == "normal":
            if monotonic() < self._heartbeat_retry_after or not session.third_beat_timeout():
                self._heartbeat_stalls = 0
                return
            self._heartbeat_stalls += 1
            if self._heartbeat_stalls >= 2:
                self._set_heartbeat_mode("trial")
            return

        # Planned closes and sessions without an ACK attempt tell us nothing.
        if not session.received or session.outcome in ("rescan", "stopped", "control_reconnect"):
            return
        # Only try the other ACK opcode after the short frame reproduced the
        # exact same silence. Never replay login: it clears terminal presence.
        if self._heartbeat_mode == "trial" and session.mode == "trial" and session.third_beat_timeout():
            self._set_heartbeat_mode("cmd06_trial")
            return
        if self._heartbeat_mode == "short" and session.sustained_replies():
            return
        self._heartbeat_retry_after = monotonic() + 30 * 60
        self._set_heartbeat_mode("normal")

    def add_listener(self, cb: StateCallback) -> Callable[[], None]:
        """Register a state-update callback; returns unsubscribe callable."""
        self._callbacks.add(cb)

        def _unsub() -> None:
            self._callbacks.discard(cb)

        return _unsub

    def add_event_listener(self, cb: EventCallback) -> Callable[[], None]:
        """Register a structured frame-event callback; returns unsubscribe callable."""
        self._event_callbacks.add(cb)

        def _unsub() -> None:
            self._event_callbacks.discard(cb)

        return _unsub

    def _notify(self) -> None:
        for cb in tuple(self._callbacks):
            try:
                cb()
            except Exception:  # noqa: BLE001
                _LOGGER.exception("Error in ThinkHome P9S state listener")

    def _emit_event(self, ev: dict) -> None:
        for cb in tuple(self._event_callbacks):
            try:
                cb(ev)
            except Exception:  # noqa: BLE001
                _LOGGER.exception("Error in ThinkHome P9S event listener")

    async def start(self) -> None:
        """Start background connection + keepalive task."""
        if self._task is not None and not self._task.done():
            return
        self._stop_event.clear()
        self._task = asyncio.create_task(self._run_loop(), name=f"thinkhome_p9s_{self.host}")

    async def stop(self) -> None:
        """Gracefully stop background task and close socket."""
        self._stop_event.set()
        self._reconnect_for_control = False
        self._cancel_pending_acks(ConnectionError("P9S client stopped"))
        if self._writer is not None:
            try:
                self._writer.close()
            except Exception:  # noqa: BLE001
                pass
        if self._task is not None:
            self._task.cancel()
            try:
                await self._task
            except asyncio.CancelledError:
                pass
            self._task = None
        self.state.connected = False
        self.state.ready = False
        self._ready_event.clear()
        self._notify()

    async def async_trigger_rescan(self, *, ac_scan: bool = False) -> None:
        """Force a fresh zero-sandbox RS-485 F0 discovery pass on the live session."""
        self._ac_scan_pending = ac_scan
        if self._writer is not None and not self._writer.is_closing():
            if self._hb_session:
                self._hb_session.outcome = "rescan"
            self._writer.close()

    @property
    def ac_refresh_targets(self) -> set[str]:
        return self._session_bound.intersection(self.state.ac_session_routes)

    def _finish_ac_refresh(self, scan: ACScan, interrupted: bool) -> None:
        if self.ac_scan is not scan or scan.status != "running":
            return
        if self._ac_refresh_timer is not None:
            self._ac_refresh_timer.cancel()
            self._ac_refresh_timer = None
        scan.finish(interrupted=interrupted)
        self._notify()

    async def async_rediscover_ac(self) -> None:
        """Refresh proven AC terminals once, without login, FE, config or route writes."""
        if self._ac_scan_pending or (self.ac_scan and self.ac_scan.status == "running"):
            raise ValueError("空调分区扫描正在进行，请等待本轮结束")
        writer = self._writer
        age = self.silent_seconds
        if (not self.state.ready or writer is None or writer.is_closing()
                or self.state.coord_id != self.expected_coord_id
                or (age is not None and age >= CONTROL_HEARTBEAT_LIMIT)):
            raise ConnectionError("网关连接未就绪，请等连接恢复后再扫描")
        targets = frozenset(self.ac_refresh_targets)
        if not targets:
            raise ValueError("这次连接还没有收到空调状态，请稍后再试")
        scan = self.ac_scan = ACScan(
            self._local_now().isoformat(timespec="seconds"), AC_SCAN_WINDOW_SECONDS,
            targets=targets, previous=frozenset(self.state.known_ac_routes),
        )
        self._notify()
        try:
            for tid in sorted(targets):
                if writer is not self._writer or not self.state.ready:
                    raise ConnectionError("刷新时网关断开")
                await self._send_raw(build_cmd0a_bind(tid, 0), manual_refresh=True)
            if scan.status != "running" or writer is not self._writer or writer.is_closing():
                raise ConnectionError("刷新时网关断开")
            self._ac_refresh_timer = asyncio.get_running_loop().call_later(
                scan.window_seconds, self._finish_ac_refresh, scan, False
            )
        except (Exception, asyncio.CancelledError):
            self._finish_ac_refresh(scan, True)
            raise

    async def wait_ready(self, timeout: float = 45.0) -> None:
        """Wait until handshake & session activation completes."""
        await asyncio.wait_for(self._ready_event.wait(), timeout=timeout)

    @property
    def silent_seconds(self) -> float | None:
        """Time since login, matching heartbeat or a bound terminal's status."""
        return monotonic() - self._last_live_signal if self._last_live_signal is not None else None

    @property
    def heartbeat_age(self) -> float | None:
        return monotonic() - self._last_heartbeat if self._last_heartbeat is not None else None

    async def _ensure_control_session(self) -> None:
        """Share the session loop's reconnect. Never replay an attempted write."""
        writer = self._writer
        age = self.silent_seconds
        if self.state.ready and writer is not None and not writer.is_closing():
            if self.expected_coord_id and self.state.coord_id != self.expected_coord_id:
                raise ConnectionError("网关身份不匹配，未发送控制指令")
            if age is None or age < CONTROL_HEARTBEAT_LIMIT:
                return
            # Invalidate before yielding, so concurrent callers wait for the same handshake.
            self.state.ready = False
            self._ready_event.clear()
            self._reconnect_for_control = True
            self.control_reconnects += 1
            _LOGGER.warning("P9S %s no heartbeat or status for %.1fs, reconnecting before control", self.host, age)
            writer.close()
        if (self._task is None or self._task.done() or self._stop_event.is_set()
                or self._task is asyncio.current_task()):
            # The reader itself drives the handshake and cannot wait for it.
            raise ConnectionError("网关尚未连接，未发送控制指令")
        if writer is not None and writer.is_closing():
            self._ready_event.clear()
        try:
            await self.wait_ready(CONTROL_READY_TIMEOUT)
        except TimeoutError as err:
            raise ConnectionError("等待网关恢复超时，未发送控制指令") from err
        if (self._stop_event.is_set() or not self.state.ready or self._writer is None
                or self._writer.is_closing() or self.state.coord_id != self.expected_coord_id):
            raise ConnectionError("网关连接未恢复，未发送控制指令")

    async def _prepare_control(self, tid: str) -> None:
        await self._ensure_control_session()
        await self._bind_if_needed(tid, for_control=True)

    async def _send_raw(
        self, raw: bytes, *, manual_refresh: bool = False,
        before_write: Callable[[], None] | None = None,
    ) -> None:
        writer = self._writer
        async with self._tx_lock:
            if writer is None or writer is not self._writer or writer.is_closing():
                raise ConnectionError("P9S TCP connection is not open")
            # Options and gateway identity can change while waiting for a reconnect or the lock.
            # Normal discovery also uses 0A and must still work in read-only mode.
            if raw[4] == 0x10 and not self.state.ready:
                raise ConnectionError("网关会话已失效，未发送控制指令")
            if raw[4] in (0x08, 0x10) or manual_refresh:
                if self._control_allowed and not self._control_allowed():
                    raise ConnectionError("当前为全局只读模式，未发送控制指令")
                if self.expected_coord_id and self.state.coord_id != self.expected_coord_id:
                    raise ConnectionError("网关身份不匹配，未发送控制指令")
            if _LOGGER.isEnabledFor(logging.DEBUG) and len(raw) >= 5 and raw[4] not in (0x06, 0x16):
                _LOGGER.debug(
                    "P9S TX cmd=0x%02X len_hi=0x%02X raw=%s",
                    raw[4],
                    raw[2],
                    raw.hex().upper(),
                )
            # Arm transactional ACKs only after acquiring the wire, before drain can yield.
            if before_write is not None:
                before_write()
            writer.write(raw)
            await writer.drain()

    async def async_set_switch(
        self,
        tid: str,
        channel: int,
        on: bool,
        *,
        wait_ack: bool = True,
        timeout: float = 3.5,
        raise_on_timeout: bool = True,
    ) -> bool:
        """Send CMD 0x10 ON/OFF to a single-power channel (P8C or P9C).

        Waits for live CMD 0x90 (sel=0x11 immediate ack or sel=0x81 poll) confirmation.
        On slower 9600 bps P9C breakers, callers may pass raise_on_timeout=False so a
        delayed RS-485 poll does not surface a false error when the TCP write succeeded.
        """
        tid_up = normalize_tid(tid)
        frame = build_cmd10_single_power(0, tid_up, channel, on)
        confirmed = await self._send_cmd10_with_ack(
            tid_up, frame, ack_key=("switch", tid_up, channel, 0),
            expected_val=int(on), wait_ack=wait_ack, timeout=timeout,
        )
        if not confirmed and raise_on_timeout:
            raise TimeoutError(f"{timeout:g} 秒内未收到网关回执，请核对实际状态")
        return confirmed

    async def _send_cmd10_with_ack(
        self,
        tid: str,
        frame: bytes,
        *,
        ack_key: tuple[str, str, int, int] | None = None,
        expected_val: int | None = None,
        wait_ack: bool = True,
        timeout: float = 4.0,
    ) -> bool:
        """Send a CMD 0x10 frame on a ready session and optionally wait for CMD 0x90 echo."""
        if wait_ack and (ack_key is None or expected_val is None):
            raise ValueError("该指令没有可匹配的设备确认，请关闭 wait_ack")
        await self._prepare_control(tid)
        return await self._write_with_ack(frame, ack_key, expected_val, wait_ack, timeout)

    async def _write_with_ack(
        self, frame: bytes, ack_key: tuple[str, str, int, int] | None,
        expected_val: int | None, wait_ack: bool, timeout: float,
    ) -> bool:
        """Arm only inside the writer lock, after terminal or slot-0 preparation."""
        if not wait_ack:
            await self._send_raw(frame)
            return True
        assert ack_key is not None and expected_val is not None
        fut = asyncio.get_running_loop().create_future()

        def arm() -> None:
            self._pending_cmd_acks.setdefault(ack_key, []).append((expected_val, fut))

        try:
            await self._send_raw(frame, before_write=arm)
            try:
                return await asyncio.wait_for(fut, timeout=timeout)
            except asyncio.TimeoutError:
                _LOGGER.debug(
                    "CMD 0x10 (key=%s, val=%s) without immediate CMD 0x90 echo within %.1fs",
                    ack_key,
                    expected_val,
                    timeout,
                )
                return False
        finally:
            if fut.done() and not fut.cancelled():
                fut.exception()  # A concurrent disconnect can fail both drain and the waiter.
            waiters = self._pending_cmd_acks.get(ack_key)
            if waiters:
                self._pending_cmd_acks[ack_key] = [w for w in waiters if w[1] is not fut]
                if not self._pending_cmd_acks[ack_key]:
                    del self._pending_cmd_acks[ack_key]

    async def async_set_ac_power(
        self, tid: str, route: int, on: bool, *, wait_ack: bool = True, timeout: float = 4.0
    ) -> bool:
        tid_up = normalize_tid(tid)
        val = 1 if on else 0
        frame = build_cmd10_ac(0, tid_up, route, AC_OP_POWER, val)
        return await self._send_cmd10_with_ack(
            tid_up,
            frame,
            ack_key=("ac_zone", tid_up, route, AC_OP_POWER),
            expected_val=val,
            wait_ack=wait_ack,
            timeout=timeout,
        )

    async def async_set_ac_mode(
        self, tid: str, route: int, mode_val: int, *, wait_ack: bool = True, timeout: float = 4.0
    ) -> bool:
        tid_up = normalize_tid(tid)
        if not 1 <= mode_val <= 6:
            raise ValueError("AC mode must be 1..6")
        frame = build_cmd10_ac(0, tid_up, route, AC_OP_MODE, mode_val)
        return await self._send_cmd10_with_ack(
            tid_up,
            frame,
            ack_key=("ac_zone", tid_up, route, AC_OP_MODE),
            expected_val=mode_val,
            wait_ack=wait_ack,
            timeout=timeout,
        )

    async def async_set_ac_fan(
        self, tid: str, route: int, fan_val: int, *, wait_ack: bool = True, timeout: float = 4.0
    ) -> bool:
        tid_up = normalize_tid(tid)
        frame = build_cmd10_ac(0, tid_up, route, AC_OP_FAN, fan_val)
        return await self._send_cmd10_with_ack(
            tid_up,
            frame,
            ack_key=("ac_zone", tid_up, route, AC_OP_FAN),
            expected_val=fan_val,
            wait_ack=wait_ack,
            timeout=timeout,
        )

    async def async_set_ac_temperature(
        self, tid: str, route: int, temp_c: float, *, wait_ack: bool = True, timeout: float = 4.0
    ) -> bool:
        tid_up = normalize_tid(tid)
        val = max(16, min(32, int(round(temp_c))))
        frame = build_cmd10_ac(0, tid_up, route, AC_OP_TARGET_TEMP, val)
        return await self._send_cmd10_with_ack(
            tid_up,
            frame,
            ack_key=("ac_zone", tid_up, route, AC_OP_TARGET_TEMP),
            expected_val=val,
            wait_ack=wait_ack,
            timeout=timeout,
        )

    async def async_set_floor_power(
        self, tid: str, route: int, on: bool, *, wait_ack: bool = True, timeout: float = 4.0
    ) -> bool:
        tid_up = normalize_tid(tid)
        # Firmware verified (0x08019864 L26561 & 0x08019618 L26283):
        # P9X-DN op=0x04 wire polarity is inverted: 0 -> RS-485 01 (ON), 1 -> RS-485 00 (OFF).
        val = 0 if on else 1
        frame = build_cmd10_floor_heat(0, tid_up, route, FLOOR_OP_POWER, val)
        return await self._send_cmd10_with_ack(
            tid_up,
            frame,
            ack_key=("floor_zone", tid_up, route, FLOOR_OP_POWER),
            expected_val=val,
            wait_ack=wait_ack,
            timeout=timeout,
        )

    async def async_set_floor_mode(
        self, tid: str, route: int, mode_val: int, *, wait_ack: bool = True, timeout: float = 4.0
    ) -> bool:
        tid_up = normalize_tid(tid)
        frame = build_cmd10_floor_heat(0, tid_up, route, FLOOR_OP_MODE, mode_val)
        return await self._send_cmd10_with_ack(
            tid_up,
            frame,
            ack_key=("floor_zone", tid_up, route, FLOOR_OP_MODE),
            expected_val=mode_val,
            wait_ack=wait_ack,
            timeout=timeout,
        )

    async def async_set_floor_temperature(
        self, tid: str, route: int, temp_c: float, *, wait_ack: bool = True, timeout: float = 4.0
    ) -> bool:
        tid_up = normalize_tid(tid)
        clamped = max(5.0, min(35.0, round(temp_c * 2.0) / 2.0))
        val16 = int(round(clamped * 10.0))
        frame = build_cmd10_floor_heat(0, tid_up, route, FLOOR_OP_TARGET_TEMP, val16)
        return await self._send_cmd10_with_ack(
            tid_up,
            frame,
            ack_key=("floor_zone", tid_up, route, FLOOR_OP_TARGET_TEMP),
            expected_val=val16,
            wait_ack=wait_ack,
            timeout=timeout,
        )

    async def async_set_floor_panel_lock(
        self, tid: str, route: int, lock_val: int, *, wait_ack: bool = True, timeout: float = 4.0
    ) -> bool:
        tid_up = normalize_tid(tid)
        frame = build_cmd10_floor_heat(0, tid_up, route, FLOOR_OP_PANEL_LOCK, lock_val)
        return await self._send_cmd10_with_ack(
            tid_up,
            frame,
            ack_key=("floor_zone", tid_up, route, FLOOR_OP_PANEL_LOCK),
            expected_val=lock_val,
            wait_ack=wait_ack,
            timeout=timeout,
        )

    async def async_set_curtain(
        self, tid: str, route: int, value: int, *, wait_ack: bool = False, timeout: float = 3.0
    ) -> bool:
        """Control P9X-CL curtain track: value=0..100 (%), 0xF2 (open), 0xF1 (stop), 0xF0 (close)."""
        tid_up = normalize_tid(tid)
        if value not in (CURTAIN_VAL_STOP, CURTAIN_VAL_CLOSE, CURTAIN_VAL_OPEN) and not (0 <= value <= 100):
            raise ValueError(f"curtain value must be 0..100 or 0xF0/0xF1/0xF2, got {value}")
        frame = build_cmd10_curtain(0, tid_up, route, value, op=CURTAIN_OP_POSITION)
        return await self._send_cmd10_with_ack(
            tid_up,
            frame,
            ack_key=("curtain", tid_up, route, CURTAIN_OP_POSITION),
            expected_val=value,
            wait_ack=wait_ack,
            timeout=timeout,
        )

    async def async_set_curtain_tilt(
        self, tid: str, route: int, tilt: int, *, wait_ack: bool = False, timeout: float = 3.0
    ) -> bool:
        """Control venetian blind slat angle (family 0x21, op=0x20, 0..100)."""
        tid_up = normalize_tid(tid)
        val = max(0, min(100, int(tilt)))
        frame = build_cmd10_curtain(0, tid_up, route, val, op=CURTAIN_OP_TILT)
        return await self._send_cmd10_with_ack(
            tid_up,
            frame,
            ack_key=("curtain", tid_up, route, CURTAIN_OP_TILT),
            expected_val=val,
            wait_ack=wait_ack,
            timeout=timeout,
        )

    async def async_set_ac_wind_dir(
        self, tid: str, route: int, wind_dir: int, *, wait_ack: bool = True, timeout: float = 4.0
    ) -> bool:
        tid_up = normalize_tid(tid)
        frame = build_cmd10_ac(0, tid_up, route, AC_OP_WIND_DIR, wind_dir)
        return await self._send_cmd10_with_ack(
            tid_up,
            frame,
            ack_key=("ac_zone", tid_up, route, AC_OP_WIND_DIR),
            expected_val=wind_dir,
            wait_ack=wait_ack,
            timeout=timeout,
        )

    async def async_set_ac_panel_lock(
        self, tid: str, route: int, lock_val: int, *, wait_ack: bool = True, timeout: float = 4.0
    ) -> bool:
        """Family 0x15 CentralAirAct panel lock: 0 unlock, 1 half lock, 2 full lock."""
        if lock_val not in (0, 1, 2):
            raise ValueError(f"AC panel lock must be 0, 1 or 2, got {lock_val}")
        tid_up = normalize_tid(tid)
        frame = build_cmd10_ac(0, tid_up, route, AC_OP_PANEL_LOCK, lock_val)
        return await self._send_cmd10_with_ack(
            tid_up,
            frame,
            ack_key=("ac_zone", tid_up, route, AC_OP_PANEL_LOCK),
            expected_val=lock_val,
            wait_ack=wait_ack,
            timeout=timeout,
        )

    async def async_set_dimmer_brightness(
        self, tid: str, channel: int, level: int, *, wait_ack: bool = True, timeout: float = 3.5
    ) -> bool:
        """Keep the tested P4DC zero command. Other dimmers use AdjustRelayAct.Close."""
        tid_up = normalize_tid(tid)
        val = max(0, min(100, int(level)))
        term = self.state.discovered_terminals.get(tid_up)
        is_p4dc = term is not None and term.hw_type == HW_TYPE_P4DC
        wire_level = 0xFF if val == 0 and not is_p4dc else val
        frame = build_cmd10_dimmer(0, tid_up, channel, DIM_OP_BRIGHTNESS, wire_level)
        return await self._send_cmd10_with_ack(
            tid_up,
            frame,
            ack_key=("dimmer", tid_up, channel, DIM_OP_BRIGHTNESS),
            expected_val=val,
            wait_ack=wait_ack,
            timeout=timeout,
        )

    async def async_set_dimmer_cct(
        self, tid: str, channel: int, kelvin: int, *, wait_ack: bool = True, timeout: float = 3.5
    ) -> bool:
        """Control family 0x12 CCT color temperature (2700..6500K)."""
        tid_up = normalize_tid(tid)
        k = max(2000, min(7000, int(kelvin)))
        frame = build_cmd10_dimmer(0, tid_up, channel, DIM_OP_CCT, k)
        return await self._send_cmd10_with_ack(
            tid_up,
            frame,
            ack_key=("dimmer", tid_up, channel, DIM_OP_CCT),
            expected_val=k,
            wait_ack=wait_ack,
            timeout=timeout,
        )

    async def async_set_dimmer_config(
        self,
        tid: str,
        channel: int,
        setting: int,
        value: int = 0,
        *,
        action: int = 0,
        wait_ack: bool = False,
        timeout: float = 3.5,
    ) -> bool:
        """Family 0x12 A0-A5 settings from AdjustRelayAct."""
        tid_up = normalize_tid(tid)
        frame = build_cmd10_dimmer_config(
            0, tid_up, channel, setting, value, action=action
        )
        return await self._send_cmd10_with_ack(tid_up, frame, wait_ack=wait_ack, timeout=timeout)

    async def async_set_dimmer_period(
        self, tid: str, channel: int, seconds: float, *, wait_ack: bool = False
    ) -> bool:
        """Family 0x12 AdjustRelayAct.ActionPeriodAdjust (seconds x10, A0)."""
        scaled = int(round(float(seconds) * 10.0))
        if not 0 <= scaled <= 0xFFFF:
            raise ValueError("dimmer period out of range")
        return await self.async_set_dimmer_config(
            tid, channel, 0xA0, scaled, wait_ack=wait_ack
        )

    async def async_set_dimmer_group(
        self,
        tid: str,
        group: int,
        kind: str | int,
        value: int,
        *,
        wait_ack: bool = True,
        timeout: float = 3.5,
    ) -> bool:
        """Family 0x12 AB brightness / AC CCT light-group control."""
        if isinstance(kind, str):
            normalized = kind.strip().lower()
            if normalized in ("brightness", "bri", "ab", "0xab"):
                op = DIM_OP_GROUP_BRIGHTNESS
            elif normalized in ("cct", "color_temp", "ac", "0xac"):
                op = DIM_OP_GROUP_CCT
            else:
                raise ValueError(f"unsupported dimmer group kind: {kind}")
        else:
            op = int(kind)
        tid_up = normalize_tid(tid)
        frame = build_cmd10_dimmer_group(0, tid_up, group, op, value)
        return await self._send_cmd10_with_ack(
            tid_up,
            frame,
            ack_key=("dimmer_group", tid_up, group, op),
            expected_val=value,
            wait_ack=wait_ack,
            timeout=timeout,
        )

    async def async_set_rgbw_rgb(
        self, tid: str, route: int, r: int, g: int, b: int, *, wait_ack: bool = False, timeout: float = 3.0
    ) -> bool:
        tid_up = normalize_tid(tid)
        frame = build_cmd10_rgbw(0, tid_up, route, RGBW_OP_RGB, r & 0xFF, g & 0xFF, b & 0xFF)
        return await self._send_cmd10_with_ack(tid_up, frame, wait_ack=wait_ack, timeout=timeout)

    async def async_set_rgbw_brightness(
        self, tid: str, route: int, level: int, *, wait_ack: bool = False, timeout: float = 3.0
    ) -> bool:
        tid_up = normalize_tid(tid)
        val = 0xFF if level == 0xFF else max(0, min(100, int(level)))
        frame = build_cmd10_rgbw(0, tid_up, route, RGBW_OP_BRIGHTNESS, 0, 0, val)
        return await self._send_cmd10_with_ack(
            tid_up,
            frame,
            ack_key=("rgbw", tid_up, route, RGBW_OP_BRIGHTNESS),
            expected_val=val,
            wait_ack=wait_ack,
            timeout=timeout,
        )

    async def async_set_rgbw_cct(
        self, tid: str, route: int, kelvin: int, *, wait_ack: bool = False, timeout: float = 3.0
    ) -> bool:
        """Control family 0x19 RGBW 2-byte CCT over sel=0x10 (op=0x02, DATA[20..21])."""
        tid_up = normalize_tid(tid)
        k = max(2000, min(7000, int(kelvin)))
        frame = build_cmd10_rgbw(0, tid_up, route, RGBW_OP_TWO_BYTE, 0, (k >> 8) & 0xFF, k & 0xFF)
        return await self._send_cmd10_with_ack(
            tid_up,
            frame,
            ack_key=("rgbw", tid_up, route, RGBW_OP_TWO_BYTE),
            expected_val=k,
            wait_ack=wait_ack,
            timeout=timeout,
        )

    async def async_set_rgbw_mode(
        self, tid: str, route: int, mode: int, *, wait_ack: bool = True, timeout: float = 3.0
    ) -> bool:
        """Family 0x19 AdjustColorLightAct.Scene (op=0x20)."""
        tid_up = normalize_tid(tid)
        if not 0 <= mode <= 255:
            raise ValueError("RGBW mode must be a byte")
        frame = build_cmd10_rgbw(0, tid_up, route, RGBW_OP_MODE, 0, 0, mode)
        return await self._send_cmd10_with_ack(
            tid_up,
            frame,
            ack_key=("rgbw", tid_up, route, RGBW_OP_MODE),
            expected_val=mode,
            wait_ack=wait_ack,
            timeout=timeout,
        )

    async def async_set_rgbw_period(
        self, tid: str, route: int, seconds: float, *, wait_ack: bool = False, timeout: float = 3.0
    ) -> bool:
        """Family 0x19 ActionPeriodAdjust (A0 00 00 <seconds*10>)."""
        tid_up = normalize_tid(tid)
        frame = build_cmd10_color_period(0, tid_up, route, seconds)
        return await self._send_cmd10_with_ack(tid_up, frame, wait_ack=wait_ack, timeout=timeout)

    async def async_set_fresh_air(
        self, tid: str, route: int, op: int, value: int, *, wait_ack: bool = True, timeout: float = 4.0
    ) -> bool:
        tid_up = normalize_tid(tid)
        frame = build_cmd10_fresh_air(0, tid_up, route, op, value)
        return await self._send_cmd10_with_ack(
            tid_up,
            frame,
            ack_key=("fresh_air", tid_up, route, op),
            expected_val=value,
            wait_ack=wait_ack,
            timeout=timeout,
        )

    async def async_set_music(
        self, tid: str, route: int, op: int, value: int, *, wait_ack: bool = False, timeout: float = 3.5
    ) -> bool:
        tid_up = normalize_tid(tid)
        frame = build_cmd10_music(0, tid_up, route, op, value)
        return await self._send_cmd10_with_ack(
            tid_up,
            frame,
            ack_key=("music", tid_up, route, op),
            expected_val=value,
            wait_ack=wait_ack,
            timeout=timeout,
        )

    async def async_set_music_tcon(
        self,
        tid: str,
        route: int,
        action: int,
        value: int,
        *,
        wait_ack: bool = False,
        timeout: float = 3.5,
    ) -> bool:
        """Family 0x18 AudioMusicAct.ControlTcon (00 value 35 action)."""
        tid_up = normalize_tid(tid)
        frame = build_cmd10_music_tcon(0, tid_up, route, action, value)
        return await self._send_cmd10_with_ack(tid_up, frame, wait_ack=wait_ack, timeout=timeout)

    async def async_set_music_relative_volume(
        self, tid: str, route: int, delta: int, *, wait_ack: bool = False
    ) -> bool:
        """Family 0x18 AUDIO_REMOTE_VOLUME (op=0x31)."""
        return await self.async_set_music(tid, route, MUS_OP_REMOTE, delta & 0xFF, wait_ack=wait_ack)

    async def async_set_music_tone(
        self,
        tid: str,
        route: int,
        *,
        treble: int | None = None,
        bass: int | None = None,
        effect: int | None = None,
        play_mode: int | None = None,
        wait_ack: bool = False,
    ) -> bool:
        """Set family 0x18 tone/effect/play-mode fields."""
        ok = True
        if treble is not None:
            ok = await self.async_set_music(tid, route, MUS_OP_TREBLE, treble & 0xFF, wait_ack=wait_ack) and ok
        if bass is not None:
            ok = await self.async_set_music(tid, route, MUS_OP_BASS, bass & 0xFF, wait_ack=wait_ack) and ok
        if effect is not None:
            ok = await self.async_set_music(tid, route, MUS_OP_EFFECT, effect & 0xFF, wait_ack=wait_ack) and ok
        if play_mode is not None:
            ok = await self.async_set_music(tid, route, MUS_OP_PLAY_MODE, play_mode & 0xFF, wait_ack=wait_ack) and ok
        return ok

    async def async_set_f1_lock(self, tid: str, *, unlock: bool) -> bool:
        """Control smart door lock via sel=0x0F, family=0x91, d18=0xD1."""
        tid_up = normalize_tid(tid)
        frame = build_cmd10_f1_lock(0, tid_up, unlock=unlock)
        ok = await self._send_cmd10_with_ack(tid_up, frame, wait_ack=False)
        if ok:
            st = self.state.f1_locks.setdefault((tid_up, 1), F1LockState())
            st.locked = not unlock
            self._notify()
        return ok

    async def async_set_legacy_lock(
        self,
        tid: str,
        action: int,
        *,
        route: int = 1,
        wait_ack: bool = False,
        timeout: float = 3.5,
    ) -> bool:
        """Family 0x22 ElectricLockAct: 0 close, 1 open, 2 emergency open,
        3 cancel alarm, 4 setting code, 5 clear code."""
        tid_up = normalize_tid(tid)
        frame = build_cmd10_legacy_lock(0, tid_up, action, route=route)
        ack_key = ("legacy_lock", tid_up, route, LOCK_OP_POWER) if action in (0, 1, 2) else None
        if action in (4, 5):
            # Reserve before reconnect / first bind can yield, even for fire-and-forget.
            key = (tid_up, route)
            if key in self._pairing:
                raise ValueError("该通道正在对码或清码，请稍后再试")
            self._pairing.add(key)
            try:
                return await self._send_cmd10_with_ack(
                    tid_up, frame, ack_key=("lock_code", tid_up, route, 0xA0),
                    expected_val=int(action == 4), wait_ack=wait_ack, timeout=timeout,
                )
            finally:
                self._pairing.remove(key)
        return await self._send_cmd10_with_ack(
            tid_up,
            frame,
            ack_key=ack_key,
            expected_val=action if ack_key else None,
            wait_ack=wait_ack,
            timeout=timeout,
        )

    async def async_set_trigger_sensor_cfg(
        self, tid: str, route: int, setting: int, value: int | None = None, *, wait_ack: bool = False
    ) -> bool:
        """Family 0x31 TriggerSensorAct A2 sensitivity."""
        tid_up = normalize_tid(tid)
        frame = build_cmd10_trigger_sensor_cfg(0, tid_up, route, setting, value)
        return await self._send_cmd10_with_ack(tid_up, frame, wait_ack=wait_ack)

    async def async_set_quantify_sensor_cfg(
        self, tid: str, route: int, setting: int, value: int | float | str, *, wait_ack: bool = False
    ) -> bool:
        """Family 0x32 QuantifySensorAct 30 associate / 31-32 thresholds / 33 calibration."""
        tid_up = normalize_tid(tid)
        frame = build_cmd10_quantify_sensor_cfg(0, tid_up, route, setting, value)
        return await self._send_cmd10_with_ack(tid_up, frame, wait_ack=wait_ack)

    async def async_set_power_detection_power(
        self, tid: str, route: int, on: bool, *, wait_ack: bool = False
    ) -> bool:
        """Family 0x39 PowerDetectionAct Open/Close (op=0x21)."""
        tid_up = normalize_tid(tid)
        frame = build_cmd10_power_detection_power(0, tid_up, route, on)
        return await self._send_cmd10_with_ack(tid_up, frame, wait_ack=wait_ack)

    async def async_set_power_detection_cfg(
        self, tid: str, route: int, setting: int, value: int, *, wait_ack: bool = False
    ) -> bool:
        """Family 0x39 PowerDetectionAct A0-A4 limits/action/ratio."""
        tid_up = normalize_tid(tid)
        frame = build_cmd10_power_detection_cfg(0, tid_up, route, setting, value)
        return await self._send_cmd10_with_ack(tid_up, frame, wait_ack=wait_ack)

    async def async_send_ir_key(
        self, tid: str, family: int, route: int, key_num: int, action: int = 1, *, wait_ack: bool = False
    ) -> bool:
        """Family 0x41 infrared / 0x51 wireless Execute(1)/Learn(2)."""
        tid_up = normalize_tid(tid)
        frame = build_cmd10_ir_key(0, tid_up, family, route, key_num, action)
        return await self._send_cmd10_with_ack(tid_up, frame, wait_ack=wait_ack)

    async def async_send_panasonic_ir_key(
        self, tid: str, key_index: int, action: int = 1, *, wait_ack: bool = False
    ) -> bool:
        """Application InfraredPanasonicAirAct: 1-based key index -> (route, key)."""
        route, key = panasonic_ir_route_key(key_index)
        return await self.async_send_ir_key(
            tid, 0x41, route, key, action, wait_ack=wait_ack
        )

    async def async_set_system_base_setting(
        self,
        tid: str,
        setting: int,
        value: int = 0,
        *,
        route: int = 1,
        view_type: int = 0,
        brand: int = 0,
        protocol: int = 0,
        model: int = 0,
        wait_ack: bool = False,
        timeout: float = 3.5,
    ) -> bool:
        """Family 0x91 SystemBaseSetAct D1-D5/DA/DB."""
        tid_up = normalize_tid(tid)
        frame = build_cmd10_system_base_setting(
            0,
            tid_up,
            route,
            setting,
            value,
            view_type=view_type,
            brand=brand,
            protocol=protocol,
            model=model,
        )
        ack_key = ("system_base", tid_up, route, setting) if setting in (0xD1, 0xD2, 0xD3, 0xD4, 0xD5) else None
        return await self._send_cmd10_with_ack(
            tid_up,
            frame,
            ack_key=ack_key,
            expected_val=value if ack_key else None,
            wait_ack=wait_ack,
            timeout=timeout,
        )

    async def async_set_kswitch_state(
        self,
        tid: str,
        route: int,
        key_num: int,
        value: int,
        *,
        selector: int = 0x10,
        wait_ack: bool = False,
    ) -> bool:
        """Family 0x62 KSwitchAct PanelStateSync (selector 0x10) / PanelQuerySync (0x21)."""
        tid_up = normalize_tid(tid)
        frame = build_cmd10_kswitch_state(0, tid_up, route, key_num, value, selector=selector)
        return await self._send_cmd10_with_ack(tid_up, frame, wait_ack=wait_ack)

    async def async_set_kswitch_energy(
        self, tid: str, route: int, key_num: int, kwh: float | str, *, wait_ack: bool = False
    ) -> bool:
        """Family 0x62 KSwitchAct.PanelEnergySync (value is kWh * 1000)."""
        try:
            amount = Decimal(str(kwh))
        except InvalidOperation as err:
            raise ValueError("invalid KSwitch energy value") from err
        if not amount.is_finite() or not 0 <= amount <= Decimal("16777.215"):
            raise ValueError("KSwitch energy value out of 24-bit range")
        value = round(amount * 1000)
        return await self.async_set_kswitch_state(
            tid, route, key_num, value, selector=0x21, wait_ack=wait_ack
        )

    async def async_set_kswitch_setting(
        self, tid: str, route: int, setting: int, **kwargs: object
    ) -> bool:
        """KSwitchSet targets a panel for A0–A2, the coordinator for A3–A5."""
        tid = normalize_tid(tid)
        if setting == 0xA0:
            cmd = kwargs.get("set_cmd")
            if cmd not in (1, 2) or not all(k in kwargs for k in ("mapping_type", "mapping_sequence", "mapping_route")):
                raise ValueError("A0 requires set_cmd=1 or 2, mapping_type, mapping_sequence and mapping_route")
            return await self._set_panel_mapping(
                tid, route, int(kwargs["mapping_type"]) - 1, str(kwargs["mapping_sequence"]),
                int(kwargs["mapping_route"]), bind=cmd == 1, wait_ack=False,
            )
        if setting in (0xA3, 0xA4, 0xA5):
            # A3–A5 replace the original address with the coordinator on the wire.
            def check_panel() -> None:
                panel = self.state.discovered_terminals.get(tid)
                if (panel is None or (panel.hw_type is not None and panel.hw_type not in PANEL_HW_TYPES)
                        or (self._owns_terminal and not self._owns_terminal(tid))):
                    raise ValueError("未发现有效面板，禁止修改网关全局设置。")

            check_panel()
            coord = await self._ensure_host_slot0_bound()
            frame = build_cmd10_kswitch_setting(0, coord, route, setting, **kwargs)
            await self._send_raw(frame, before_write=check_panel)
            return True
        frame = build_cmd10_kswitch_setting(0, tid, route, setting, **kwargs)
        return await self._send_cmd10_with_ack(tid, frame, wait_ack=False)

    @staticmethod
    def _bound_type(value: int | str) -> int:
        if isinstance(value, str):
            name = value.strip().lower()
            name = {"air": "ac", "fresh": "fresh_air"}.get(name, name)
            value = NAME_TO_PANEL_CLIMATE_TYPE.get(name, 0) - 1
        if value not in (0, 1, 2):
            raise ValueError("KSwitch type must be ac, floor_heat or fresh_air")
        return value

    async def async_bind_kswitch_target(
        self, panel_tid: str, panel_route: int, bound_type: int | str,
        target_tid: str, target_route: int = 1, *, direct_connection: bool = False,
        write_panel: bool = True, wait_ack: bool = False, timeout: float = 3.0,
    ) -> bool:
        return await self._set_panel_mapping(
            panel_tid, panel_route, self._bound_type(bound_type), target_tid, target_route,
            bind=True, direct=direct_connection, write_panel=write_panel,
            wait_ack=wait_ack, timeout=timeout,
        )

    async def async_unbind_kswitch_target(
        self, panel_tid: str, panel_route: int, bound_type: int | str = 0, *,
        write_panel: bool = True, wait_ack: bool = False, timeout: float = 3.0,
    ) -> bool:
        kind = self._bound_type(bound_type)
        binding = self.state.kswitch_bindings.get((normalize_tid(panel_tid), panel_route, kind))
        if binding is None:
            raise ValueError("no matching KSwitch binding")
        return await self._set_panel_mapping(
            panel_tid, panel_route, kind, binding.target_tid, binding.target_route,
            bind=False, write_panel=write_panel, wait_ack=wait_ack, timeout=timeout,
        )

    def _owns_mapping(self, binding: KSwitchBinding) -> bool:
        return self._owns_terminal is None or (
            self._owns_terminal(binding.panel_tid) and self._owns_terminal(binding.target_tid)
        )

    def _commit_mapping(self, binding: KSwitchBinding, bind: bool) -> None:
        if bind:
            binding.updated_at = datetime.now().isoformat(timespec="seconds")
            self.state.kswitch_bindings[binding.key] = binding
        else:
            self.state.kswitch_bindings.pop(binding.key, None)

    async def _set_panel_mapping(
        self, panel: str, route: int, kind: int, target: str, zone: int, *,
        bind: bool, wait_ack: bool, direct: bool | None = None,
        write_panel: bool = True, timeout: float = 3.0,
    ) -> bool:
        """All A0 entry points share one in-flight operation per panel slot."""
        binding = KSwitchBinding(panel, route, kind, target, zone)
        key = binding.key
        if key in self._mapping_pending:
            raise ValueError("该面板路由正在等待绑定确认")
        old = self.state.kswitch_bindings.get(key)
        if not bind and old and (old.target_tid, old.target_route) != (binding.target_tid, zone):
            raise ValueError("解绑目标与当前绑定不一致")
        # Legacy K8pro mapping alone must not turn on HA software relaying.
        if direct is None:
            direct = old.direct_connection if old else True
        binding.direct_connection = direct
        if not write_panel:
            self._commit_mapping(binding, bind)
            self._notify()
            return True

        frame = build_cmd10_kswitch_setting(
            0, binding.panel_tid, route, 0xA0, set_cmd=1 if bind else 2,
            mapping_type=kind + 1, mapping_sequence=binding.target_tid, mapping_route=zone,
        )
        loop = asyncio.get_running_loop()
        result = loop.create_future()
        pending = (binding, bind, result)

        def arm() -> None:
            if not self._owns_mapping(binding):
                raise ValueError("绑定终端的网关归属已变更")
            if key in self._mapping_pending or self.state.kswitch_bindings.get(key) is not old:
                raise ValueError("面板绑定已变更，请重新确认目标")
            self._mapping_pending[key] = pending

        def expire() -> None:
            if self._mapping_pending.get(key) is pending:
                del self._mapping_pending[key]
                if not result.done():
                    result.set_result(False)

        try:
            await self._prepare_control(binding.panel_tid)
            await self._send_raw(frame, before_write=arm)
            # A non-blocking caller returns after TX. State still requires an echo.
            timer = loop.call_later(timeout, expire)
            result.add_done_callback(lambda _: timer.cancel())
            return await result if wait_ack else True
        except (Exception, asyncio.CancelledError):
            expire()
            raise

    def _confirm_mapping(self, ev: dict) -> bool:
        key = (ev["tid"], ev["route"], ev["climate_type"] - 1)
        pending = self._mapping_pending.get(key)
        if pending is None:
            return False
        binding, bind, result = pending
        if (result.done() or ev["bound"] != bind or ev["target_tid"] != binding.target_tid
                or ev["zone_route"] != binding.target_route):
            return False
        del self._mapping_pending[key]
        if not self._owns_mapping(binding):
            result.set_result(False)
            return False
        self._commit_mapping(binding, bind)
        result.set_result(True)
        return True

    async def async_set_wall_switch(
        self,
        tid: str,
        set_cmd: int,
        category: int,
        *,
        device_num: int = 0,
        device_key: int = 0,
        switch_num: int = 0,
        switch_act: int = 0,
        layout: str = "write",
        panel_id: str = "",
        panel_num: int = 0,
    ) -> bool:
        """Family 0x61 WallSwitchSet write/wireless/status/setting layouts."""
        tid_up = normalize_tid(tid)
        frame = build_cmd10_wall_switch(
            0,
            tid_up,
            set_cmd,
            category,
            device_num,
            device_key,
            switch_num,
            switch_act,
            layout=layout,
            panel_id=panel_id,
            panel_num=panel_num,
        )
        return await self._send_cmd10_with_ack(tid_up, frame, wait_ack=False)

    async def async_set_curtain_legacy(
        self, tid: str, route: int, action: int, *, wait_ack: bool = False
    ) -> bool:
        """Family 0x21 legacy motor command (0 stop, 1 open, 2 close)."""
        tid_up = normalize_tid(tid)
        frame = build_cmd10_curtain_legacy(0, tid_up, route, action)
        ack_key = ("curtain", tid_up, route, 0x00)
        return await self._send_cmd10_with_ack(
            tid_up,
            frame,
            ack_key=ack_key,
            expected_val=action,
            wait_ack=wait_ack,
            timeout=3.0,
        )

    async def async_set_curtain_function(
        self, tid: str, route: int, function: int, value: int, *, wait_ack: bool = False
    ) -> bool:
        """Family 0x21 auxiliary/angle/tilt/position control op at d20."""
        tid_up = normalize_tid(tid)
        frame = build_cmd10_curtain_function(0, tid_up, route, function, value)
        ack_key = ("curtain", tid_up, route, function)
        return await self._send_cmd10_with_ack(
            tid_up,
            frame,
            ack_key=ack_key,
            expected_val=value,
            wait_ack=wait_ack,
            timeout=3.0,
        )

    async def async_set_curtain_config(
        self, tid: str, route: int, setting: int, value: int = 0, *, wait_ack: bool = False
    ) -> bool:
        """Family 0x21 A0/B0/C0/D0/E0 configuration write."""
        tid_up = normalize_tid(tid)
        frame = build_cmd10_curtain_config(0, tid_up, route, setting, value)
        return await self._send_cmd10_with_ack(tid_up, frame, wait_ack=wait_ack)

    async def async_trigger_keypad_scene(
        self, tid: str, family: int, channel: int, op: int = 0x01, param: int = 0x00
    ) -> bool:
        tid_up = normalize_tid(tid)
        frame = build_cmd10_keypad_scene(0, tid_up, family, channel, op, param)
        return await self._send_cmd10_with_ack(tid_up, frame, wait_ack=False)

    async def async_query_device(self, tid: str, family: int, route: int = 1, op: int = 0) -> bool:
        """Active read-only status query (0x21 op=0x90 or 0x22/0x39/0x62 sel=0x20)."""
        tid_up = normalize_tid(tid)
        frame = build_cmd10_query(0, tid_up, family, route, op)
        return await self._send_cmd10_with_ack(tid_up, frame, wait_ack=False)

    async def async_send_raw(
        self,
        tid: str,
        family: int,
        route: int = 1,
        *,
        sel: int = 0x10,
        d18: int = 0,
        d19: int = 0,
        d20: int = 0,
        d21: int = 0,
    ) -> bool:
        """Send an arbitrary 22-byte CMD 0x10 passthrough frame."""
        tid_up = normalize_tid(tid)
        frame = build_cmd10_raw(0, tid_up, sel, family, route, d18, d19, d20, d21)
        return await self._send_cmd10_with_ack(tid_up, frame, wait_ack=False)

    async def async_upload_local_pattern(
        self,
        pattern_num: int,
        items: Sequence[dict[str, object]],
        *,
        timeout: float = 4.0,
    ) -> int:
        """Upload a P9S local scene table (family 0x92 writeLocalPattern).

        Each item: {target_tid, route, res_type, key_num, value, delay_time?}.
        All frames are validated before the first write.
        """
        if not self.state.ready or self._in_discovery_window:
            raise ConnectionError("网关正在连接或扫描总线，请稍后再上传本地场景表")
        if not self.state.connected or self._writer is None or self._writer.is_closing():
            raise ConnectionError("P9S TCP connection is not open")
        coord_id = self.state.coord_id or self.expected_coord_id
        if not coord_id:
            raise ConnectionError("P9S coord_id is not known yet")
        if not items or len(items) > 128:
            raise ValueError("local pattern must contain 1..128 items")
        writer = self._writer
        if self._control_allowed and not self._control_allowed():
            raise ConnectionError("当前为全局只读模式，未发送控制指令")
        frames: list[bytes] = []
        targets: set[str] = set()
        total = len(items)
        for index, item in enumerate(items, 1):
            if not isinstance(item, dict):
                raise ValueError("local pattern item must be a mapping")
            try:
                res_type = item["res_type"]
                if isinstance(res_type, str):
                    res_type = int(res_type, 16)
                route = item["route"]
                key = item["key_num"]
                delay = item.get("delay_time", item.get("delay", 0))
                if any(type(v) is not int for v in (route, res_type, key, delay)):
                    raise ValueError("route, res_type, key_num and delay_time must be integers")
                target = normalize_tid(str(item["target_tid"]))
                targets.add(target)
                frames.append(build_cmd10_local_pattern(
                    0, coord_id, pattern_num, total, index, target,
                    route, res_type, key, item["value"], delay,
                ))
            except (KeyError, TypeError, ValueError) as err:
                raise ValueError(f"invalid local pattern item #{index}: {err}") from err

        async with self._pattern_lock:
            for index, frame in enumerate(frames, 1):
                if (writer is not self._writer or not self.state.ready or self._in_discovery_window
                        or coord_id != (self.state.coord_id or self.expected_coord_id)):
                    raise ConnectionError("网关会话已变更，停止上传场景")
                result = asyncio.get_running_loop().create_future()

                def arm() -> None:
                    if self._owns_terminal and not all(map(self._owns_terminal, targets)):
                        raise ValueError("场景目标的网关归属已变更，停止上传")
                    self._pattern_ack = (coord_id, pattern_num, total, index, result)

                try:
                    await self._send_raw(frame, before_write=arm)
                    if not await asyncio.wait_for(result, timeout):
                        raise ValueError(f"网关拒绝场景 {pattern_num} 的第 {index}/{total} 项")
                except asyncio.TimeoutError as err:
                    raise TimeoutError(f"场景 {pattern_num} 第 {index}/{total} 项未收到确认") from err
                finally:
                    self._pattern_ack = None
                    if result.done() and not result.cancelled():
                        # drain() and the reader may both fail on the same disconnect.
                        result.exception()
        return total

    async def _sync_reported_clock(self) -> None:
        """Respond to the latest clock report, never to a heartbeat or timer alone."""
        if not self._clock_sync_pending:
            return
        if self.state.upgrading or (self._control_allowed and not self._control_allowed()):
            self._clock_sync_pending = False
            return
        if self._in_discovery_window or not self.state.ready:
            return
        self._clock_sync_pending = False
        try:
            await self.async_sync_time(source="gateway_report")
        except (OSError, ValueError) as err:
            _LOGGER.warning("Automatic gateway time sync skipped or failed: %s", err)

    async def async_sync_time(
        self, dt: datetime | None = None, *, source: str = "manual"
    ) -> datetime:
        """Send local wall time. TCP drain is not a gateway or panel acknowledgement."""
        coord_id = self.state.coord_id or self.expected_coord_id
        prior_writes = self.state.time_sync_count
        automatic = source == "gateway_report"

        def check_clock_write() -> None:
            if self.state.upgrading:
                raise ConnectionError("网关正在升级，请稍后再校时")
            if not self.state.ready or self._in_discovery_window:
                raise ConnectionError("网关正在连接或扫描总线，请稍后再校时")
            if not self.state.connected or self._writer is None or self._writer.is_closing():
                raise ConnectionError("P9S TCP connection is not open")
            # The discovery close task can race a new report or a manual write.
            if automatic and (
                self.state.time_sync_count != prior_writes or not self.state.gateway_clock_needs_sync
            ):
                raise ConnectionError("网关时钟已更新，取消排队的自动校时")

        if not coord_id:
            raise ConnectionError("P9S coord_id is not known yet")
        check_clock_write()
        sent_at = self._local_now()
        now = sent_at if dt is None else dt
        if dt is not None and dt.tzinfo is not None:
            now = dt.astimezone(sent_at.tzinfo)
        # Coalesce repeated uploads in one wall-clock second, not manual requests.
        sent_iso = sent_at.isoformat(timespec="seconds")
        if automatic and self.state.clock_sent_at == sent_iso:
            return now
        frame = build_cmd08_time_sync(0, coord_id, now)
        await self._send_raw(frame, before_write=check_clock_write)
        self.state.clock_sent_year_order = "big"
        self.state.last_time_sync_iso = now.isoformat(timespec="seconds")
        self.state.clock_sent_at = sent_iso
        self.state.clock_source = source
        self.state.gateway_report_after_send = False
        self.state.time_sync_count += 1
        if self._hb_session:
            self._hb_session.last_clock = monotonic()
        _LOGGER.info(
            "Sent P9S clock request (%s); K8pro screen not verified: %s",
            source,
            self.state.last_time_sync_iso,
        )
        self._notify()
        return now

    async def _ensure_host_slot0_bound(self) -> str:
        """Ensure P9S slot 0 (hw_type=0x0038 host_tid) is bound before global fam=0x62 writes."""
        await self._ensure_control_session()
        coord_id = self.state.coord_id or self.expected_coord_id
        if not coord_id:
            raise ConnectionError("P9S coord_id is not known yet")
        host_tid = self.state.host_tid
        if not host_tid:
            for tid_cand, term in self.state.discovered_terminals.items():
                if term.hw_type == HW_TYPE_P9S:
                    host_tid = tid_cand
                    self.state.host_tid = tid_cand
                    break
        if host_tid:
            await self._prepare_control(host_tid)
        return coord_id

    async def async_set_panel_show_item(
        self,
        tid: str,
        item: int,
        enabled: bool,
        *,
        wait_ack: bool = True,
        timeout: float = 3.0,
    ) -> bool:
        """Toggle per-K8pro screen alternating item (op=0xA1: 1=Power, 3=Temp, 4=Time)."""
        tid_up = normalize_tid(tid)
        frame = build_cmd10_panel_show_item(0, tid_up, item, enabled)
        # Only the matching 0xA1 echo updates the live display state.
        confirmed = await self._send_cmd10_with_ack(
            tid_up,
            frame,
            ack_key=("panel_display", tid_up, item, PANEL_OP_SHOW_ITEM),
            expected_val=1 if enabled else 0,
            wait_ack=wait_ack,
            timeout=timeout,
        )
        if wait_ack and not confirmed:
            raise TimeoutError("未收到面板显示设置回报，请核对面板")
        return confirmed

    async def _panel_write_needs_update(self, frame: bytes, op: int) -> bool:
        """An unconfirmed write is provisional only if no newer report arrived during drain."""
        revision = None

        def snapshot() -> None:
            nonlocal revision
            revision = self._panel_reports.get(op)

        await self._send_raw(frame, before_write=snapshot)
        return revision == self._panel_reports.get(op)

    async def async_set_panel_night_mode(
        self,
        mode: int,
        *,
        wait_ack: bool = False,
        timeout: float = 5.0,
    ) -> bool:
        """Set global K8pro night/indicator display rule (op=0xA3: 0=off, 1=always, 2=night_off, 4=when_on)."""
        coord_id = await self._ensure_host_slot0_bound()
        frame = build_cmd10_panel_night_mode(0, coord_id, mode)
        if wait_ack:
            return await self._write_with_ack(
                frame, ("panel_global", coord_id, 1, PANEL_OP_NIGHT_MODE), mode, True, timeout
            )
        if await self._panel_write_needs_update(frame, PANEL_OP_NIGHT_MODE):
            self.state.panel_global.night_mode = mode
            self._notify()
        return True

    async def async_set_panel_color(
        self,
        op: int,
        r: int,
        g: int,
        b: int,
        *,
        is_7bit: bool = False,
        wait_ack: bool = False,
        timeout: float = 5.0,
    ) -> bool:
        """Set global K8pro backlight (0xA4) or indicator (0xA5) RGB color."""
        coord_id = await self._ensure_host_slot0_bound()
        frame = build_cmd10_panel_color(0, coord_id, op, r, g, b, is_7bit=is_7bit)
        if is_7bit:
            rgb7 = (max(0, min(127, int(r))), max(0, min(127, int(g))), max(0, min(127, int(b))))
        else:
            rgb7 = panel_rgb_8to7(r, g, b)
        if wait_ack:
            expected_val = (rgb7[0] << 16) | (rgb7[1] << 8) | rgb7[2]
            return await self._write_with_ack(
                frame, ("panel_global", coord_id, 1, op), expected_val, True, timeout
            )
        if await self._panel_write_needs_update(frame, op):
            rgb8 = panel_rgb_7to8(*rgb7)
            if op == PANEL_OP_BG_COLOR:
                self.state.panel_global.bg_rgb7 = rgb7
                self.state.panel_global.bg_rgb = rgb8
            else:
                self.state.panel_global.ind_rgb7 = rgb7
                self.state.panel_global.ind_rgb = rgb8
            self._notify()
        return True

    async def _ensure_host_tid_bound(self) -> str:
        """Resolve and CMD 0x0A-bind P9S slot-0 host_tid (required by fam=0x61 gateway-level ops)."""
        await self._ensure_host_slot0_bound()
        host_tid = self.state.host_tid
        if not host_tid:
            raise ConnectionError("P9S slot-0 host_tid (hw=0x0038) has not been discovered yet")
        return host_tid.upper()

    async def async_bind_panel_key(
        self,
        panel_tid: str,
        key_num: int,
        target_type: int,
        *,
        target_tid: str = "",
        channel: int = 1,
        global_ch: int | None = None,
        route: int = 1,
        curtain_action: int = PANEL_CURTAIN_ACTION_OPEN,
        scene_id: int = 1,
        gesture: int = PANEL_GESTURE_SINGLE,
        label: str = "",
        wait_ack: bool = True,
        timeout: float = 3.0,
    ) -> bool:
        """Directly bind a K8pro physical button (1..10) + gesture -> P9S flash 0x50000."""
        panel_up = normalize_tid(panel_tid)
        target_up = normalize_tid(target_tid) if target_tid else ""
        arg1 = 0
        arg2 = 0
        resolved_ch = 0
        if target_type == PANEL_TARGET_SWITCH:
            if global_ch is not None:
                arg1 = int(global_ch)
            else:
                if not target_up:
                    raise ValueError("switch binding requires target_tid or global_ch")
                gch = self.state.resolve_global_ch(target_up, channel)
                if gch is None:
                    raise ValueError(
                        f"无法从终端 {target_up} (ch={channel}) 换算全局通道号，请确认目标设备已完成发现或直接提供 global_ch"
                    )
                arg1 = gch
                resolved_ch = int(channel)
            if not (1 <= arg1 <= 254):
                raise ValueError(f"global_ch must be 1..254, got {arg1}")
        elif target_type == PANEL_TARGET_CURTAIN:
            arg1 = int(route)
            arg2 = int(curtain_action)
        elif target_type == PANEL_TARGET_HA_EVENT:
            arg1 = 0
            arg2 = 0
        elif target_type == PANEL_TARGET_LOCAL_SCENE:
            if not (1 <= int(scene_id) <= 64):
                raise ValueError(f"local scene_id must be 1..64, got {scene_id}")
            arg1 = int(scene_id)
        else:
            # Dimmer (0x40) / CCT (0x50): caller supplies global index in global_ch or channel + arg2 in route
            arg1 = int(global_ch) if global_ch is not None else int(channel)
            arg2 = int(route)

        frame = build_cmd10_panel_key_bind(
            0, panel_up, target_type, arg1, arg2, key_num, gesture
        )
        now_iso = datetime.now().isoformat(timespec="seconds")
        self.state.panel_key_bindings[(panel_up, int(key_num), int(gesture))] = PanelKeyBinding(
            panel_tid=panel_up,
            key_num=int(key_num),
            gesture=int(gesture),
            target_type=int(target_type),
            target_arg1=arg1,
            target_arg2=arg2,
            target_tid=target_up,
            target_channel=resolved_ch if target_type == PANEL_TARGET_SWITCH else int(route),
            label=label,
            updated_at=now_iso,
        )
        self._notify()
        expected_val = (int(target_type) << 16) | (arg1 << 8) | int(gesture)
        return await self._send_cmd10_with_ack(
            panel_up,
            frame,
            ack_key=("panel_key_bind", panel_up, int(key_num), PANEL_BIND_OP_BIND),
            expected_val=expected_val,
            wait_ack=wait_ack,
            timeout=timeout,
        )

    async def async_unbind_panel_key(
        self,
        panel_tid: str,
        key_num: int,
        *,
        gesture: int = PANEL_GESTURE_SINGLE,
        wait_ack: bool = True,
        timeout: float = 3.0,
    ) -> bool:
        """Clear a K8pro physical button (1..10) + gesture binding from P9S flash 0x50000."""
        panel_up = normalize_tid(panel_tid)
        frame = build_cmd10_panel_key_unbind(0, panel_up, key_num, gesture)
        self.state.panel_key_bindings.pop((panel_up, int(key_num), int(gesture)), None)
        self._notify()
        return await self._send_cmd10_with_ack(
            panel_up,
            frame,
            ack_key=("panel_key_bind", panel_up, int(key_num), PANEL_BIND_OP_UNBIND),
            expected_val=int(gesture),
            wait_ack=wait_ack,
            timeout=timeout,
        )

    async def async_start_panel_key_learning(
        self,
        target_type: int,
        *,
        target_tid: str = "",
        channel: int = 1,
        route: int = 1,
        curtain_action: int = PANEL_CURTAIN_ACTION_OPEN,
        scene_id: int = 1,
        label: str = "",
    ) -> bool:
        """Put P9S into ~30s interactive button learning mode (press any wall key to bind)."""
        target_up = normalize_tid(target_tid) if target_tid else ""
        arg1 = 0
        arg2 = 0
        if target_type == PANEL_TARGET_SWITCH:
            if not target_up:
                raise ValueError("switch learning mode requires target_tid")
            wire_tid = target_up
            arg1 = int(channel)
            arg2 = 0
        elif target_type == PANEL_TARGET_CURTAIN:
            wire_tid = await self._ensure_host_tid_bound()
            arg1 = int(route)
            arg2 = int(curtain_action)
        elif target_type == PANEL_TARGET_HA_EVENT:
            wire_tid = await self._ensure_host_tid_bound()
            arg1 = 0
            arg2 = 0
        elif target_type == PANEL_TARGET_LOCAL_SCENE:
            if not (1 <= int(scene_id) <= 64):
                raise ValueError(f"local scene_id must be 1..64, got {scene_id}")
            wire_tid = await self._ensure_host_tid_bound()
            arg1 = int(scene_id)
            arg2 = 0
        else:
            wire_tid = target_up if target_up else await self._ensure_host_tid_bound()
            arg1 = int(channel)
            arg2 = int(route)

        frame = build_cmd10_panel_key_learn_start(
            0, wire_tid, target_type, arg1, arg2
        )
        self.state.panel_learning_active = True
        self.state.panel_learning_target = {
            "target_type": int(target_type),
            "target_tid": target_up,
            "target_channel": int(channel) if target_type == PANEL_TARGET_SWITCH else int(route),
            "arg1": arg1,
            "arg2": arg2,
            "label": label,
            "started_at": datetime.now().isoformat(timespec="seconds"),
        }
        self._notify()
        return await self._send_cmd10_with_ack(wire_tid, frame, wait_ack=False)

    async def async_cancel_panel_key_learning(
        self,
        *,
        wait_ack: bool = True,
        timeout: float = 3.0,
    ) -> bool:
        """Cancel active P9S button learning mode (target=host_tid slot-0, op=0x04)."""
        host_tid = await self._ensure_host_tid_bound()
        frame = build_cmd10_panel_key_learn_cancel(0, host_tid)
        self.state.panel_learning_active = False
        self.state.panel_learning_target = None
        self._notify()
        return await self._send_cmd10_with_ack(
            host_tid,
            frame,
            ack_key=("panel_key_learn", host_tid, 0, PANEL_BIND_OP_CANCEL_LEARN),
            expected_val=0,
            wait_ack=wait_ack,
            timeout=timeout,
        )

    async def async_set_panel_key_led(
        self,
        panel_tid: str,
        key_num: int,
        on: bool,
        *,
        wait_ack: bool = True,
        timeout: float = 3.0,
    ) -> bool:
        """Toggle an individual K8pro button LED indicator ON/OFF (fam=0x61 sub=0x03)."""
        panel_up = normalize_tid(panel_tid)
        frame = build_cmd10_panel_key_led(0, panel_up, key_num, on)
        self.state.panel_key_leds[(panel_up, int(key_num))] = bool(on)
        self._notify()
        return await self._send_cmd10_with_ack(
            panel_up,
            frame,
            ack_key=("panel_key_led", panel_up, int(key_num), PANEL_BIND_SUB_LED),
            expected_val=1 if on else 0,
            wait_ack=wait_ack,
            timeout=timeout,
        )

    async def async_bind_panel_climate(
        self,
        panel_tid: str,
        climate_type: int,
        target_tid: str,
        route: int = 1,
        *,
        bind: bool = True,
        wait_ack: bool = True,
        timeout: float = 3.0,
    ) -> bool:
        """Bind/unbind K8pro built-in LCD climate screen (AC=1/Floor=2/FreshAir=3, fam=0x62 op=0xA0)."""
        return await self._set_panel_mapping(
            panel_tid, 1, climate_type - 1, target_tid, route,
            bind=bind, wait_ack=wait_ack, timeout=timeout,
        )

    def _confirm_command(self, key: tuple[str, str, int, int], value: int | None) -> None:
        # No request ID on the wire: consume only the oldest matching write.
        for expected, fut in self._pending_cmd_acks.get(key, ()):
            if expected == value and not fut.done():
                fut.set_result(True)
                break

    def _cancel_pending_acks(self, exc: Exception) -> None:
        for _, _, result in self._mapping_pending.values():
            if not result.done():
                result.set_result(False)
        self._mapping_pending.clear()
        if self._pattern_ack is not None:
            result = self._pattern_ack[-1]
            if not result.done():
                result.set_exception(exc)
            self._pattern_ack = None
        for waiters in self._pending_cmd_acks.values():
            for _, fut in waiters:
                if not fut.done():
                    fut.set_exception(exc)
        self._pending_cmd_acks.clear()

    async def _bind_if_needed(self, tid: str, *, for_control: bool = False) -> None:
        # A second command must not overtake the first during its 0A settling time.
        # Never keep the TCP write lock while waiting for a terminal.
        writer = self._writer
        async with self._bind_locks.setdefault(tid, asyncio.Lock()):
            if writer is not self._writer or (for_control and not self.state.ready):
                raise ConnectionError("绑定终端时网关断开，未发送控制指令")
            if tid in self._session_bound:
                return
            await self._send_raw(build_cmd0a_bind(tid, 0, online=True))
            if for_control:
                await asyncio.sleep(0.15)
            if writer is not self._writer or (for_control and not self.state.ready):
                raise ConnectionError("绑定终端时网关断开，未发送控制指令")
            self._session_bound.add(tid)
            if tid not in self._bind_terminals:
                self._bind_terminals.append(tid)

    async def _send_mapped(self, binding: KSwitchBinding, tid: str, frame: bytes) -> None:
        """A persisted binding may be stale, or change while a relay waits for TX."""
        def check() -> None:
            if (self.state.kswitch_bindings.get(binding.key) is not binding
                    or binding.key in self._mapping_pending or not self._owns_mapping(binding)):
                raise ValueError("面板绑定或网关归属已变更，取消转发")

        check()
        await self._prepare_control(tid)
        await self._send_raw(frame, before_write=check)

    async def _handle_kswitch_action(self, ev: dict) -> None:
        op, val = ev["op"], ev["val"]
        kind = (op >> 4) - 1
        binding = self.state.kswitch_bindings.get((ev["tid"], ev["route"], kind))
        if binding is None or binding.direct_connection or binding.key in self._mapping_pending:
            return
        tid, route = binding.target_tid, binding.target_route
        if op in (17, 18, 19, 20):
            if op == 17:
                val = int(bool(val))
            elif op == 18 and not 1 <= val <= 6:
                return
            elif op == 20:
                val = max(16, min(32, val))
            code = (AC_OP_POWER, AC_OP_MODE, AC_OP_FAN, AC_OP_TARGET_TEMP)[op - 17]
            frame = build_cmd10_ac(0, tid, route, code, val)
        elif op == 33:
            # Both KSwitch and P9X-DN use 0=ON, 1=OFF.
            if val not in (0, 1):
                return
            frame = build_cmd10_floor_heat(0, tid, route, FLOOR_OP_POWER, val)
        elif op == 34:
            frame = build_cmd10_floor_heat(0, tid, route, FLOOR_OP_TARGET_TEMP, max(5, min(35, val)) * 10)
        elif op in (49, 50):
            code = FA_OP_POWER if op == 49 else FA_OP_SUPPLY_FAN
            frame = build_cmd10_fresh_air(0, tid, route, code, int(bool(val)) if op == 49 else val)
        else:
            return
        await self._send_mapped(binding, tid, frame)

    async def _handle_kswitch_query(self, ev: dict) -> None:
        key = int(ev["key"])
        kind = (key >> 4) - 1
        if kind not in (0, 1, 2):
            return  # 0x40 is an energy request, not a climate binding.
        binding = self.state.kswitch_bindings.get((ev["tid"], ev["route"], kind))
        if binding is None or binding.key in self._mapping_pending:
            return
        target = (binding.target_tid, binding.target_route)
        zones = (self.state.ac_zones, self.state.floor_zones, self.state.fresh_airs)
        zone = zones[kind].get(target)
        if zone is None or zone.online is None:
            return
        value = None
        if key in (16, 32, 48):
            value = int(zone.online)
        elif not zone.online:
            return
        elif key in (17, 33, 49) and zone.power_on is not None:
            value = int(not zone.power_on if key == 33 else zone.power_on)
        elif key == 18:
            value = zone.mode
        elif key in (19, 50):
            value = zone.fan_speed
        elif key in (20, 34) and zone.target_temp_c is not None:
            value = round(zone.target_temp_c * (10 if key == 34 else 1))
        if value is not None and value >= 0:
            frame = build_cmd10_kswitch_state(0, ev["tid"], ev["route"], key, value, selector=0x21)
            await self._send_mapped(binding, binding.panel_tid, frame)

    async def _sync_kswitch_feedback(self, ev: dict) -> None:
        """Mirror raw device values, including inverted floor power and tenths."""
        kind, keys = _PANEL_FEEDBACK[ev["type"]]
        key = keys.get(ev["op"])
        online_key = (kind + 1) << 4
        updates = []
        if key == online_key:
            if ev["was_online"] != bool(ev["val"]):
                updates.append((online_key, int(bool(ev["val"]))))
        else:
            if ev["was_online"] is False:
                updates.append((online_key, 1))
            if key is not None:
                updates.append((key, ev["val"]))
        for binding in tuple(self.state.kswitch_bindings.values()):
            if (binding.direct_connection or binding.bound_type != kind
                    or binding.target_tid != ev["tid"] or binding.target_route != ev["route"]
                    or binding.key in self._mapping_pending):
                continue
            try:
                for key, value in updates:
                    frame = build_cmd10_kswitch_state(
                        0, binding.panel_tid, binding.panel_route, key, value, selector=0x10
                    )
                    await self._send_mapped(binding, binding.panel_tid, frame)
            except ValueError as err:
                # One stale mapping must not stop updates to the other panels.
                _LOGGER.debug("Skipping KSwitch feedback: %s", err)

    async def _handle_frame(self, frame: Frame5A) -> list[dict]:
        session = self._hb_session
        received = monotonic()
        if session:
            session.last_rx = received
        if frame.cmd == 0x04:
            cid = frame.data[:8].hex().upper()
            if len(frame.data) < 8 or cid != self.state.coord_id or (
                self.expected_coord_id and cid != self.expected_coord_id
            ):
                if session:
                    session.ignored += 1
                _LOGGER.debug("Ignored unmatched P9S heartbeat host=%s bytes=%d", self.host, len(frame.data))
                return []
        if _LOGGER.isEnabledFor(logging.DEBUG):
            d = frame.data
            if frame.cmd == 0x90 and len(d) >= 13:
                _LOGGER.debug(
                    "P9S RX cmd=0x90 len_hi=0x%02X tid=%s sub=0x%02X fam=0x%02X body=%s",
                    frame.seq,
                    d[:8].hex().upper(),
                    d[11],
                    d[12],
                    d[13:].hex().upper(),
                )
            elif frame.cmd == 0x07 and len(d) >= 11:
                plen = d[10]
                _LOGGER.debug(
                    "P9S RX cmd=0x07 len_hi=0x%02X tid=%s sub=%d payload=%s",
                    frame.seq,
                    d[:8].hex().upper(),
                    d[9],
                    d[11 : 11 + plen].hex().upper(),
                )
            elif frame.cmd == 0x09 and len(d) >= 18:
                _LOGGER.debug(
                    "P9S RX cmd=0x09 len_hi=0x%02X coord=%s tid=%s",
                    frame.seq,
                    d[:8].hex().upper(),
                    d[10:18].hex().upper(),
                )
            elif frame.cmd == 0x04:
                _LOGGER.debug(
                    "P9S RX cmd=0x04 heartbeat (#%d) host=%s",
                    self.state.heartbeat_count + 1,
                    self.host,
                )
            else:
                _LOGGER.debug(
                    "P9S RX cmd=0x%02X len_hi=0x%02X data=%s",
                    frame.cmd,
                    frame.seq,
                    d.hex().upper(),
                )

        # Exactly one reply per matching heartbeat. A failed write must reach
        # the session loop instead of marking this connection healthy.
        if frame.cmd == 0x04:
            if session:
                session.received += 1
                if session.first_beat is None:
                    session.first_beat = received
                session.last_beat = received
            short = self._heartbeat_mode in ("trial", "short")
            cmd06 = self._heartbeat_mode in ("cmd06_trial", "cmd06")
            ack = build_ebrain_heartbeat_ack() if cmd06 else build_cmd16_heartbeat_ack(0, short=short)
            try:
                await self._send_raw(ack)
            except OSError:
                if session and session.outcome == "connected":
                    session.outcome = "heartbeat_write_failed"
                raise
            elapsed_ms = (monotonic() - received) * 1000
            if session:
                if cmd06:
                    session.cmd06_writes += 1
                elif short:
                    session.short_writes += 1
                else:
                    session.normal_writes += 1
                if session.outcome == "connected" and session.sustained_replies():
                    if self._heartbeat_mode == "trial":
                        self._set_heartbeat_mode("short")
                    elif self._heartbeat_mode == "cmd06_trial":
                        # Experimental: retain in memory only, never on disk.
                        self._set_heartbeat_mode("cmd06")
                session.max_write_ms = max(session.max_write_ms, elapsed_ms)
            _LOGGER.debug("P9S TX cmd=0x%02X len_hi=0x%02X host=%s bytes=%d write_ms=%.2f",
                          ack[4], ack[2], self.host, len(ack), elapsed_ms)

        px_revision = self.state.px_revision
        events = self.state.apply_frame(frame)
        # Downlink traffic can postpone the next heartbeat. Only an actual
        # reply from this session can extend the grace period, never a TX.
        if frame.cmd == 0x90 and events and frame.data[:8].hex().upper() in self._session_bound:
            self._last_live_signal = monotonic()
            if session and any(e["type"] == "ac_zone" and e["valid_report"] for e in events):
                session.last_ac_status = received
        if self.ac_scan is not None and frame.cmd == 0x90 and frame.data[11:12] == b"\x81":
            for event in events:
                self.ac_scan.observe(event)
        if frame.cmd == 0x04:
            self._last_live_signal = self._last_heartbeat = received
            if self.ac_scan is not None:
                self.ac_scan.heartbeat()
        for ev in events:
            if ev.get("type") == "discovered":
                try:
                    await self._bind_if_needed(ev["tid"])
                except Exception as err:  # noqa: BLE001
                    _LOGGER.debug("Failed auto-binding discovered tid %s: %s", ev["tid"], err)
            elif ev.get("type") == "local_pattern_ack" and self._pattern_ack is not None:
                pending = self._pattern_ack
                if pending[:4] == (ev["tid"], ev["route"], ev["total"], ev["index"]) and not pending[-1].done():
                    pending[-1].set_result(ev["ok"])
            elif ev.get("type") == "time_request":
                self.state.record_gateway_clock(self._local_now())
                # Only the latest report in this session can trigger a deferred write.
                self._clock_sync_pending = (
                    ev["tid"] == self.state.coord_id
                    and (not self.expected_coord_id or ev["tid"] == self.expected_coord_id)
                    and self.state.gateway_clock_needs_sync
                )
                await self._sync_reported_clock()
            elif ev.get("type") == "switch":
                self._confirm_command(("switch", ev["tid"], ev["channel"], 0), int(ev["on"]))
            elif ev.get("type") == "panel_climate_bind":
                if not self._confirm_mapping(ev):
                    continue
            elif ev["type"] in ("kswitch_action", "kswitch_query"):
                if self.state.ready and (not self._control_allowed or self._control_allowed()):
                    try:
                        if ev["type"] == "kswitch_action":
                            await self._handle_kswitch_action(ev)
                        else:
                            await self._handle_kswitch_query(ev)
                    except (OSError, ValueError) as err:
                        _LOGGER.warning("KSwitch %s failed: %s", ev["type"], err)
            elif ev.get("type") in (
                "ac_zone",
                "floor_zone",
                "curtain",
                "dimmer",
                "dimmer_group",
                "rgbw",
                "fresh_air",
                "music",
                "legacy_lock",
                "lock_code",
                "system_base",
                "panel_display",
                "panel_global",
                "panel_key_bind",
                "panel_key_learn",
                "panel_key_led",
            ):
                if ev["type"] == "panel_global":
                    op = ev["op"]
                    self._panel_reports[op] = self._panel_reports.get(op, 0) + 1
                ack_tid = (
                    (self.state.coord_id or self.expected_coord_id or ev["tid"])
                    if ev.get("type") == "panel_global"
                    else ev["tid"]
                )
                ack_key = (ev["type"], ack_tid, ev["route"], ev["op"])
                self._confirm_command(ack_key, ev.get("val"))
            if (ev["type"] in _PANEL_FEEDBACK and self.state.kswitch_bindings
                    and self.state.ready and (not self._control_allowed or self._control_allowed())):
                try:
                    await self._sync_kswitch_feedback(ev)
                except OSError as err:
                    _LOGGER.warning("KSwitch feedback sync failed: %s", err)
            self._emit_event(ev)
        if events or self.state.px_revision != px_revision:
            self._notify()
        return events

    async def _pump_for(
        self,
        reader: asyncio.StreamReader,
        parser: StreamParser5A,
        duration: float,
        *,
        stop_on_cmd: int | None = None,
    ) -> bool:
        """Read and handle frames for up to `duration` seconds. Returns True if stop_on_cmd seen."""
        deadline = asyncio.get_running_loop().time() + duration
        while not self._stop_event.is_set():
            remaining = deadline - asyncio.get_running_loop().time()
            if remaining <= 0:
                return False
            try:
                chunk = await asyncio.wait_for(reader.read(4096), timeout=remaining)
            except asyncio.TimeoutError:
                return False
            if not chunk:
                raise ConnectionError("P9S peer closed connection")
            matched = False
            for frame in parser.feed(chunk):
                if stop_on_cmd == 0x03 and not matched:
                    # Never bind terminals or reply to an unverified connection.
                    if frame.cmd != 0x03 or len(frame.data) < 10:
                        continue
                await self._handle_frame(frame)
                if frame.cmd == stop_on_cmd:
                    if self.expected_coord_id and self.state.coord_id != self.expected_coord_id:
                        return True  # caller handles mismatched gateway
                    matched = True
            # feed() consumed the entire chunk, including any following heartbeat.
            if matched:
                return True
        return False

    async def _try_rediscover_host(self, *, force: bool = False) -> bool:
        """Attempt to re-locate our P9S gateway on the LAN by matching expected_coord_id."""
        coord_id = self.expected_coord_id or self.state.coord_id
        if not coord_id:
            return False
        now = asyncio.get_running_loop().time()
        if not force and (now - self._last_rediscover_ts) < self.rediscover_cooldown:
            return False
        self._last_rediscover_ts = now

        prefix = self.subnet_prefix or subnet_prefix_from_ip(self.host)
        _LOGGER.info(
            "Re-scanning LAN (prefix=%s) to locate ThinkHome P9S coord_id=%s after DHCP IP change...",
            prefix,
            coord_id,
        )
        try:
            if self._rediscover_fn is not None:
                gw = await self._rediscover_fn(coord_id, prefix, self.port)
            else:
                gw = await async_find_gateway_by_coord_id(
                    coord_id,
                    subnet_prefix=prefix,
                    port=self.port,
                    rounds=2,
                    round_interval=8.0,
                    connection_factory=self._connection_factory,
                )
        except Exception as err:  # noqa: BLE001
            _LOGGER.warning("LAN re-discovery for coord_id=%s failed: %s", coord_id, err)
            return False

        if gw is None:
            _LOGGER.info("LAN re-discovery did not find coord_id=%s yet", coord_id)
            return False

        if gw.host != self.host:
            old_host = self.host
            self.host = gw.host
            new_prefix = subnet_prefix_from_ip(gw.host)
            if new_prefix:
                self.subnet_prefix = new_prefix
            self.ip_migration_count += 1
            _LOGGER.warning(
                "ThinkHome P9S (%s) moved IP via DHCP: %s -> %s (source=%s)",
                coord_id,
                old_host,
                gw.host,
                gw.source,
            )
            if self._on_host_changed is not None:
                try:
                    self._on_host_changed(gw.host)
                except Exception:  # noqa: BLE001
                    _LOGGER.exception("Error in on_host_changed callback")
            self._notify()
        return True

    async def _run_single_session(self) -> None:
        _LOGGER.info("Connecting to ThinkHome P9S at %s:%s", self.host, self.port)
        reader, writer = await asyncio.wait_for(
            self._connection_factory(self.host, self.port),
            timeout=5.0,
        )
        self._writer = writer
        self.state.upgrading = False
        self._clock_sync_pending = False
        session = self._hb_session = _HeartbeatSession(monotonic(), mode=self._heartbeat_mode)
        self._last_heartbeat = None
        self._last_live_signal = None
        self._session_bound.clear()
        self._bind_locks.clear()
        self.state.ac_session_routes.clear()
        for zones in (self.state.ac_zones, self.state.floor_zones, self.state.fresh_airs):
            for zone in zones.values():
                zone.online = None
        self._session_was_ready = False
        self.state.connected = True
        self.state.ready = False
        self._ready_event.clear()
        self._notify()

        parser = StreamParser5A()
        discovery_opened = False
        scan: ACScan | None = None
        window = self.discovery_window
        close_disc_task: asyncio.Task[None] | None = None

        async def _close_discovery_later(cid: str, delay: float) -> None:
            nonlocal discovery_opened
            await asyncio.sleep(delay)
            if discovery_opened and not self._stop_event.is_set():
                try:
                    await self._send_raw(
                        build_cmdfe_discovery(cid, enable=False, seq=0)
                    )
                    discovery_opened = False
                    session.closed_discovery = monotonic()
                    _LOGGER.info(
                        "Live zero-sandbox discovery window finished (coord=%s, discovered=%d)",
                        cid,
                        len(self.state.discovered_terminals),
                    )
                except Exception:  # noqa: BLE001
                    _LOGGER.warning("Failed to close P9S discovery; reconnecting")
                    session.outcome = "discovery_close_failed"
                    writer.close()  # reconnect rather than leaving the session stuck in discovery
                    return
            self._in_discovery_window = False
            if scan is not None:
                scan.finish(interrupted=discovery_opened)
                self._notify()
            # A gateway may report only once during login. Use fresh HA time
            # after closing discovery, never a timestamp cached during the scan.
            await self._sync_reported_clock()

        try:
            # Step 1: CMD 0x02 auth challenge -> wait CMD 0x03
            authed = False
            prev_coord = self.state.coord_id
            self.state.coord_id = None
            for _ in range(3):
                await self._send_raw(build_cmd02_challenge(0))
                if await self._pump_for(reader, parser, 2.0, stop_on_cmd=0x03):
                    authed = True
                    break
            if not authed or not self.state.coord_id:
                self.state.coord_id = prev_coord
                raise TimeoutError("P9S did not reply CMD 0x03 to CMD 0x02 challenge")

            # Verify gateway identity (protects against DHCP IP swap between two gateways)
            if self.expected_coord_id and self.state.coord_id != self.expected_coord_id:
                wrong_cid = self.state.coord_id
                self.state.coord_id = self.expected_coord_id
                raise _WrongGatewayError(
                    f"Gateway at {self.host}:{self.port} replied coord_id={wrong_cid}, "
                    f"expected {self.expected_coord_id}"
                )
            if not self.expected_coord_id:
                self.expected_coord_id = self.state.coord_id

            # Consume only after verifying the gateway. Keep the normal window
            # for future reconnects and do not send any extra control frames.
            if self._ac_scan_pending and not writer.is_closing():
                self._ac_scan_pending = False
                window = max(window, AC_SCAN_WINDOW_SECONDS)
                scan = self.ac_scan = ACScan(self._local_now().isoformat(timespec="seconds"), window)
                self._notify()

            # Step 2: ALWAYS open RAM discovery flag *0x200001C6 = 1 around CMD 0x05(0x01)
            # so P9S dynamically discovers ALL live RS-485 sub-devices on every session!
            self._in_discovery_window = True
            await self._send_raw(
                build_cmdfe_discovery(self.state.coord_id, enable=True, seq=0)
            )
            discovery_opened = True
            await self._pump_for(reader, parser, 0.25)

            await self._send_raw(build_cmd05_login_ok(0))
            await self._pump_for(reader, parser, self.post_login_wait)

            # Idempotent reinforcement of *0x200001C6 = 1 right after CMD 0x05
            await self._send_raw(
                build_cmdfe_discovery(self.state.coord_id, enable=True, seq=0)
            )

            # Fast re-bind any terminals already seen in an earlier session (does not stop
            # newly added / unseen terminals from emitting CMD 0x09 during the F0 sweep!)
            for tid in tuple(self._bind_terminals):
                if self._stop_event.is_set():
                    return
                if tid in self._session_bound:
                    continue
                await self._bind_if_needed(tid)
                await self._pump_for(reader, parser, self.bind_interval)

            # Non-blocking background timer cleanly closes CMD 0xFE 0x10 after RS-485 F0 sweep
            close_disc_task = asyncio.create_task(
                _close_discovery_later(self.state.coord_id, window)
            )

            self._last_live_signal = monotonic()
            session.ready = self._last_live_signal
            self.state.ready = True
            self._session_was_ready = True
            self._ready_event.set()
            self._notify()
            _LOGGER.info(
                "ThinkHome P9S session ready (host=%s, coord=%s; live RS-485 discovery active for %.0fs)",
                self.host,
                self.state.coord_id,
                window,
            )

            # Step 3: Steady-state push/heartbeat/dynamic-discovery loop
            while not self._stop_event.is_set():
                try:
                    chunk = await asyncio.wait_for(reader.read(4096), timeout=self.read_timeout)
                except asyncio.TimeoutError as err:
                    session.outcome = "read_timeout"
                    raise TimeoutError(
                        f"No traffic/heartbeat from P9S for {self.read_timeout}s"
                    ) from err
                if not chunk:
                    if session.outcome == "connected":
                        session.outcome = "peer_closed"
                    raise ConnectionError("P9S TCP peer closed")
                for frame in parser.feed(chunk):
                    await self._handle_frame(frame)
        except Exception as err:
            if session.outcome == "connected":
                session.outcome = type(err).__name__
            raise
        finally:
            if self._stop_event.is_set():
                session.outcome = "stopped"
            elif self._reconnect_for_control:
                session.outcome = "control_reconnect"
            self._hb_history.append(session.snapshot())
            self._finish_heartbeat_session(session)
            self._hb_session = None
            self.state.ready = False
            self._ready_event.clear()
            if self.ac_scan is not None and self.ac_scan.targets:
                self._finish_ac_refresh(self.ac_scan, True)
            if scan is not None:
                scan.finish(interrupted=True)
            if close_disc_task is not None:
                close_disc_task.cancel()
                try:
                    await close_disc_task
                except asyncio.CancelledError:
                    pass
            if discovery_opened and self.state.coord_id and not writer.is_closing():
                try:
                    await self._send_raw(
                        build_cmdfe_discovery(
                            self.state.coord_id, enable=False, seq=0
                        )
                    )
                except Exception:  # noqa: BLE001
                    pass
            self._cancel_pending_acks(ConnectionError("P9S connection dropped"))
            self._in_discovery_window = False
            self.state.connected = False
            self._last_heartbeat = self._last_live_signal = None
            self._writer = None
            writer.close()
            try:
                await writer.wait_closed()
            except Exception:  # noqa: BLE001
                pass
            self._notify()

    async def _run_loop(self) -> None:
        consecutive_failures = 0
        while not self._stop_event.is_set():
            self._session_was_ready = False
            try:
                await self._run_single_session()
                consecutive_failures = 0
            except asyncio.CancelledError:
                raise
            except _WrongGatewayError as err:
                _LOGGER.warning("%s; triggering immediate DHCP IP re-discovery", err)
                found = await self._try_rediscover_host(force=True)
                if found:
                    consecutive_failures = 0
                    continue
                consecutive_failures += 1
                delay = self.reconnect_delays[min(consecutive_failures - 1, len(self.reconnect_delays) - 1)]
                try:
                    await asyncio.wait_for(self._stop_event.wait(), timeout=delay)
                except asyncio.TimeoutError:
                    continue
            except Exception as err:  # noqa: BLE001
                if self._reconnect_for_control:
                    self._reconnect_for_control = False
                    consecutive_failures = 0
                    continue
                if self._session_was_ready:
                    consecutive_failures = 1
                else:
                    consecutive_failures += 1
                delay = self.reconnect_delays[min(consecutive_failures - 1, len(self.reconnect_delays) - 1)]
                _LOGGER.warning(
                    "ThinkHome P9S connection lost/failed (host=%s:%s, %s, attempt=%d); retrying in %.1fs",
                    self.host,
                    self.port,
                    str(err) or type(err).__name__,
                    consecutive_failures,
                    delay,
                )
                if consecutive_failures >= self.rediscover_after_failures:
                    found = await self._try_rediscover_host(force=False)
                    if found:
                        consecutive_failures = 0
                        continue
                try:
                    await asyncio.wait_for(self._stop_event.wait(), timeout=delay)
                except asyncio.TimeoutError:
                    continue
