"""One connection's spontaneous AC reports, isolated from restored HA state."""
from __future__ import annotations

from dataclasses import dataclass, field
from time import monotonic
from typing import Any


@dataclass
class ACScan:
    started_at: str
    window_seconds: float
    status: str = "running"
    elapsed_seconds: float | None = None
    targets: frozenset[str] = frozenset()
    previous: frozenset[tuple[str, int]] = frozenset()
    _start: float = field(default_factory=monotonic)
    _first: dict[tuple[str, int], float] = field(default_factory=dict)
    _active: set[tuple[str, int]] = field(default_factory=set)
    _heartbeat_count: int = 0
    _last_heartbeat_s: float | None = None

    def heartbeat(self) -> None:
        if self.status == "running":
            self._heartbeat_count += 1
            self._last_heartbeat_s = round(monotonic() - self._start, 2)

    def observe(self, event: dict[str, Any]) -> None:
        if self.status != "running" or event["type"] != "ac_zone":
            return
        key = (event["tid"], event["route"])
        if not 1 <= key[1] <= 64 or (self.targets and key[0] not in self.targets):
            return
        self._first.setdefault(key, round(monotonic() - self._start, 2))
        # A zero-only slot can appear in a poll. Never use a cached positive
        # value from another connection to count it in this observation.
        if event["valid_report"]:
            self._active.add(key)

    def finish(self, *, interrupted: bool) -> None:
        if self.status == "running":
            self.status = "interrupted" if interrupted else "finished"
            self.elapsed_seconds = round(monotonic() - self._start, 2)

    @property
    def summary(self) -> str:
        label = {"running": "扫描中", "interrupted": "扫描中断", "finished": "扫描结束"}[self.status]
        if self.targets:
            new = sorted(self._active - self.previous)
            summary = f"{label}，收到 {len(self._active)} 路，新增 {len(new)} 路"
            if new and len(self.targets) == 1:
                summary += "（" + "、".join(str(route) for _, route in new[:12]) + "）"
            return summary
        summary = f"{label}，收到 {len(self._active)} 路有效状态"
        if len({tid for tid, _ in self._active}) == 1:
            routes = "、".join(str(route) for _, route in sorted(self._active))
            return f"{summary}（{routes}）"
        return summary

    def snapshot(self) -> dict[str, Any]:
        return {
            "mode": "rediscover" if self.targets else "extended",
            "target_count": len(self.targets),
            "new_routes": [
                {"terminal_suffix": tid[-4:], "route": route}
                for tid, route in sorted(self._active - self.previous) if self.targets
            ],
            "status": self.status,
            "started_at": self.started_at,
            "window_seconds": self.window_seconds,
            "elapsed_seconds": self.elapsed_seconds,
            "heartbeat_count": self._heartbeat_count,
            "last_heartbeat_s": self._last_heartbeat_s,
            "valid_route_count": len(self._active),
            "reports": [
                {
                    "terminal_suffix": tid[-4:],
                    "route": route,
                    "first_report_s": first,
                    "has_valid_state": (tid, route) in self._active,
                }
                for (tid, route), first in sorted(self._first.items())
            ],
        }
