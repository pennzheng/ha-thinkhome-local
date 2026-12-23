"""Pure-Python LAN gateway discovery & zero-sandbox full-house terminal discovery.

Zero Home Assistant dependencies — can be used directly in CLI scripts and unit tests.

Discovery architecture (live-verified 2026-11-21 on ThinkHome P9S FW 1.29.1):
  1. LAN Gateway Discovery:
       - Passive UDP 1011 beacon listener (catches P9S during USR startup/idle broadcast)
       - Multi-round concurrent TCP 3030 scan + read-only CMD 0x02 -> CMD 0x03 handshake
         (spans the ~15-30s USR-WIFI232 idle reboot window)
  2. Zero-Sandbox Full-House Sub-Device Discovery:
       - CMD 0x02 -> CMD 0x03 (learns coord_id)
       - CMD 0xFE (coord_id + 00 00 00 11) -> enables RAM flag *0x200001C6 = 1
       - CMD 0x05 (0x01) -> zeroes RAM present flags & triggers ~25s RS-485 F0 sweep
       - Collects every CMD 0x09 emitted by FUN_08007378 -> immediately binds via CMD 0x0A
       - Collects CMD 0x07 sub5 (hw_type / fw_version / physical_num) & initial CMD 0x90
       - Cleanly closes discovery mode via CMD 0xFE (coord_id + 00 00 00 10)
"""
from __future__ import annotations

import asyncio
from dataclasses import dataclass
import logging
import socket
from typing import Awaitable, Callable

from .const import (
    DEFAULT_DISCOVERY_POST_SECONDS,
    DEFAULT_DISCOVERY_SCAN_SECONDS,
    DEFAULT_PORT,
    DiscoveredTerminal,
    HW_TYPE_P9S,
)
from .protocol import (
    P9SStateStore,
    StreamParser5A,
    build_cmd02_challenge,
    build_cmd05_login_ok,
    build_cmd0a_bind,
    build_cmd16_heartbeat_ack,
    build_cmdfe_discovery,
    parse_udp1011_beacon,
)

_LOGGER = logging.getLogger(__name__)

ConnectionFactory = Callable[[str, int], Awaitable[tuple[asyncio.StreamReader, asyncio.StreamWriter]]]


async def _default_open_connection(
    host: str, port: int
) -> tuple[asyncio.StreamReader, asyncio.StreamWriter]:
    return await asyncio.open_connection(host, port)


@dataclass(frozen=True)
class DiscoveredGateway:
    host: str
    port: int
    coord_id: str
    source: str  # "tcp3030" | "udp1011"


@dataclass
class DiscoveryResult:
    host: str
    port: int
    coord_id: str
    host_tid: str
    mac: str | None
    fw_version: str | None
    terminals: list[DiscoveredTerminal]


def detect_local_subnet_prefix() -> str | None:
    """Return local /24 IPv4 prefix (e.g. '192.168.0') without external dependencies."""
    sock = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
    try:
        for target in (("192.168.0.1", 80), ("192.168.1.1", 80), ("8.8.8.8", 80)):
            try:
                sock.connect(target)
                ip = sock.getsockname()[0]
                parts = ip.split(".")
                if len(parts) == 4 and not ip.startswith("127."):
                    return f"{parts[0]}.{parts[1]}.{parts[2]}"
            except OSError:
                continue
        return None
    finally:
        sock.close()


async def async_probe_p9s(
    host: str,
    port: int = DEFAULT_PORT,
    timeout: float = 8.0,
    *,
    connect_timeout: float = 3.0,
    connection_factory: ConnectionFactory = _default_open_connection,
) -> str:
    """Read-only handshake probe (CMD 0x02 -> CMD 0x03). Returns coord_id hex."""
    reader, writer = await asyncio.wait_for(
        connection_factory(host, port),
        timeout=min(timeout, connect_timeout),
    )
    parser = StreamParser5A()
    try:
        loop = asyncio.get_running_loop()
        deadline = loop.time() + timeout
        for _ in range(3):
            writer.write(build_cmd02_challenge(seq=0))
            await writer.drain()
            step_end = min(deadline, loop.time() + 2.2)
            while True:
                remaining = step_end - loop.time()
                if remaining <= 0:
                    break
                try:
                    chunk = await asyncio.wait_for(reader.read(4096), timeout=remaining)
                except asyncio.TimeoutError:
                    break
                if not chunk:
                    raise ConnectionError("P9S closed connection during CMD 0x02 probe")
                for frame in parser.feed(chunk):
                    if frame.cmd == 0x03 and len(frame.data) >= 10:
                        return frame.data[:8].hex().upper()
        raise TimeoutError(f"No CMD 0x03 response from {host}:{port}")
    finally:
        writer.close()
        try:
            await writer.wait_closed()
        except Exception:  # noqa: BLE001
            pass


class _UDP1011Protocol(asyncio.DatagramProtocol):
    def __init__(self, hits: dict[str, DiscoveredGateway], port: int) -> None:
        self._hits = hits
        self._port = port

    def datagram_received(self, data: bytes, addr: tuple[str, int]) -> None:
        parsed = parse_udp1011_beacon(data)
        if parsed:
            ip = parsed["ip"] or addr[0]
            self._hits[ip] = DiscoveredGateway(
                host=ip,
                port=self._port,
                coord_id=parsed["coord_id"],
                source="udp1011",
            )


async def async_discover_lan_gateways(
    subnet_prefix: str | None = None,
    *,
    port: int = DEFAULT_PORT,
    rounds: int = 2,
    round_interval: float = 10.0,
    connect_timeout: float = 1.0,
    concurrency: int = 48,
    listen_udp1011: bool = True,
    connection_factory: ConnectionFactory = _default_open_connection,
) -> list[DiscoveredGateway]:
    """Auto-discover ThinkHome P9S gateways on the LAN.

    Combines passive UDP 1011 beacon listening with multi-round TCP 3030 scanning
    (each candidate verified via read-only CMD 0x02 -> CMD 0x03) so gateways in the
    USR-WIFI232 15-30s idle reboot window are reliably discovered.
    """
    prefix = (subnet_prefix or "").strip().rstrip(".") or detect_local_subnet_prefix()
    hits: dict[str, DiscoveredGateway] = {}

    udp_transport: asyncio.DatagramTransport | None = None
    if listen_udp1011:
        loop = asyncio.get_running_loop()
        try:
            udp_transport, _ = await loop.create_datagram_endpoint(
                lambda: _UDP1011Protocol(hits, port),
                local_addr=("0.0.0.0", 1011),
                reuse_port=False,
            )
        except OSError as err:
            _LOGGER.debug("Could not bind UDP 1011 passive listener (%s); using TCP scan only", err)

    sem = asyncio.Semaphore(concurrency)

    async def _probe_ip(ip: str) -> None:
        async with sem:
            try:
                cid = await async_probe_p9s(
                    ip,
                    port,
                    timeout=3.0,
                    connect_timeout=connect_timeout,
                    connection_factory=connection_factory,
                )
            except Exception:  # noqa: BLE001
                return
            hits[ip] = DiscoveredGateway(host=ip, port=port, coord_id=cid, source="tcp3030")

    try:
        for rnd in range(max(1, rounds)):
            if prefix:
                tasks = [asyncio.create_task(_probe_ip(f"{prefix}.{i}")) for i in range(1, 255)]
                await asyncio.gather(*tasks, return_exceptions=True)
            else:
                await asyncio.sleep(min(round_interval, 5.0))
            if hits:
                break
            if rnd + 1 < rounds:
                await asyncio.sleep(round_interval)
    finally:
        if udp_transport is not None:
            udp_transport.close()

    return sorted(
        hits.values(),
        key=lambda gw: tuple(int(p) for p in gw.host.split(".")) if gw.host.count(".") == 3 else (0,),
    )


def subnet_prefix_from_ip(host: str) -> str | None:
    """Extract '/24' prefix like '192.168.0' from an IPv4 address string."""
    parts = host.strip().split(".")
    if len(parts) == 4 and all(p.isdigit() and 0 <= int(p) <= 255 for p in parts):
        return f"{parts[0]}.{parts[1]}.{parts[2]}"
    return None


async def async_find_gateway_by_coord_id(
    expected_coord_id: str,
    *,
    subnet_prefix: str | None = None,
    port: int = DEFAULT_PORT,
    rounds: int = 2,
    round_interval: float = 8.0,
    connect_timeout: float = 1.0,
    listen_udp1011: bool = True,
    connection_factory: ConnectionFactory = _default_open_connection,
) -> DiscoveredGateway | None:
    """Re-locate a specific P9S gateway on the LAN after a DHCP IP change by matching coord_id."""
    target = expected_coord_id.upper()
    gateways = await async_discover_lan_gateways(
        subnet_prefix=subnet_prefix,
        port=port,
        rounds=rounds,
        round_interval=round_interval,
        connect_timeout=connect_timeout,
        listen_udp1011=listen_udp1011,
        connection_factory=connection_factory,
    )
    for gw in gateways:
        if gw.coord_id.upper() == target:
            return gw
    return None


async def async_discover_p9s_devices(
    host: str,
    port: int = DEFAULT_PORT,
    *,
    scan_seconds: float = DEFAULT_DISCOVERY_SCAN_SECONDS,
    post_seconds: float = DEFAULT_DISCOVERY_POST_SECONDS,
    connect_retries: int = 8,
    retry_delay: float = 3.0,
    connection_factory: ConnectionFactory = _default_open_connection,
) -> DiscoveryResult:
    """Zero-sandbox full-house physical terminal discovery against a P9S gateway.

    Strictly read-only (never sends CMD 0x10 or CMD 0x08). Automatically retries
    TCP connect across USR-WIFI232 idle reboot windows, enables RAM discovery flag
    *0x200001C6 via CMD 0xFE 0x11, triggers RS-485 F0 sweep via CMD 0x05(0x01),
    binds every discovered terminal via CMD 0x0A, collects hardware type / version /
    phyNum and initial telemetry, then cleanly closes discovery via CMD 0xFE 0x10.
    """
    reader: asyncio.StreamReader | None = None
    writer: asyncio.StreamWriter | None = None
    last_err: Exception | None = None

    for attempt in range(1, max(1, connect_retries) + 1):
        try:
            reader, writer = await asyncio.wait_for(
                connection_factory(host, port),
                timeout=5.0,
            )
            break
        except Exception as exc:  # noqa: BLE001
            last_err = exc
            _LOGGER.debug(
                "Discovery connect attempt %d/%d to %s:%d failed: %s",
                attempt,
                connect_retries,
                host,
                port,
                exc,
            )
            if attempt < connect_retries:
                await asyncio.sleep(retry_delay)

    if reader is None or writer is None:
        raise ConnectionError(f"Unable to connect to ThinkHome P9S at {host}:{port}: {last_err}")

    store = P9SStateStore()
    parser = StreamParser5A()
    bound_sent: set[str] = set()
    bind_queue: list[str] = []
    discovery_opened = False
    discovery_closed = False

    async def _send(raw: bytes) -> None:
        writer.write(raw)
        await writer.drain()

    async def _drain_binds() -> None:
        while bind_queue:
            tid = bind_queue.pop(0)
            if tid in bound_sent:
                continue
            bound_sent.add(tid)
            await _send(build_cmd0a_bind(tid, 0, online=True))
            await asyncio.sleep(0.12)

    async def _pump(duration: float, stop_cond: Callable[[], bool] | None = None) -> bool:
        loop = asyncio.get_running_loop()
        deadline = loop.time() + duration
        while True:
            await _drain_binds()
            if stop_cond is not None and stop_cond():
                return True
            remaining = deadline - loop.time()
            if remaining <= 0:
                return False
            try:
                chunk = await asyncio.wait_for(reader.read(4096), timeout=min(0.25, remaining))
            except asyncio.TimeoutError:
                continue
            if not chunk:
                raise ConnectionError("P9S closed TCP connection during discovery")
            for frame in parser.feed(chunk):
                if frame.cmd == 0x04:
                    await _send(build_cmd16_heartbeat_ack(0))
                events = store.apply_frame(frame)
                for ev in events:
                    if ev.get("type") == "discovered":
                        tid = ev["tid"]
                        if tid not in bound_sent and tid not in bind_queue:
                            bind_queue.append(tid)
            await _drain_binds()
            if stop_cond is not None and stop_cond():
                return True

    try:
        # Step 1: CMD 0x02 -> CMD 0x03 (obtain coord_id)
        for _ in range(3):
            await _send(build_cmd02_challenge(0))
            if await _pump(2.5, stop_cond=lambda: store.coord_id is not None):
                break
        if not store.coord_id:
            raise TimeoutError(f"No CMD 0x03 auth response from {host}:{port}")

        # Step 2: Open RAM discovery flag *0x200001C6 = 1 BEFORE CMD 0x05
        await _send(build_cmdfe_discovery(store.coord_id, enable=True, seq=0))
        discovery_opened = True
        await _pump(0.3)

        # Step 3: CMD 0x05(0x01) -> zeroes RAM present flags & launches RS-485 F0 sweep
        await _send(build_cmd05_login_ok(0))
        await _pump(0.45)

        # Idempotent reinforcement right after CMD 0x05
        await _send(build_cmdfe_discovery(store.coord_id, enable=True, seq=0))

        # Step 4: Collect all CMD 0x09 sub-device reports & auto-bind via CMD 0x0A
        await _pump(scan_seconds)

        # Step 5: Close discovery flag cleanly (*0x200001C6 = 0)
        await _send(build_cmdfe_discovery(store.coord_id, enable=False, seq=0))
        discovery_closed = True

        # Step 6: Brief passive telemetry window (captures P8C/P9C initial ON/OFF & AC routes)
        if post_seconds > 0:
            await _pump(post_seconds)
    finally:
        if discovery_opened and not discovery_closed and store.coord_id:
            try:
                await _send(build_cmdfe_discovery(store.coord_id, enable=False, seq=0))
            except Exception:  # noqa: BLE001
                pass
        writer.close()
        try:
            await writer.wait_closed()
        except Exception:  # noqa: BLE001
            pass

    terminals = list(store.discovered_terminals.values())
    # Ensure P9S host terminal is first if present
    terminals.sort(key=lambda t: (0 if t.hw_type == HW_TYPE_P9S else 1, t.hw_type or 0xFFFF, t.physical_num, t.tid))

    host_tid = store.host_tid
    if not host_tid:
        for t in terminals:
            if t.hw_type == HW_TYPE_P9S:
                host_tid = t.tid
                break
    if not host_tid:
        host_tid = store.coord_id

    return DiscoveryResult(
        host=host,
        port=port,
        coord_id=store.coord_id,
        host_tid=host_tid,
        mac=store.mac,
        fw_version=store.fw_version,
        terminals=terminals,
    )
