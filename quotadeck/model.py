"""Strict, unit-aware telemetry types. Unknown, quota and usage are different."""

from __future__ import annotations

from dataclasses import dataclass, field, asdict, replace
from datetime import datetime
import math
import time


def num(value):
    if isinstance(value, bool) or not isinstance(value, (int, float, str)):
        return None
    try:
        n = float(value)
    except ValueError:
        return None
    return n if math.isfinite(n) and n >= 0 else None


def timestamp(value):
    n = num(value)
    if n is not None and 1_000_000_000 <= n <= 4_000_000_000:
        return int(n)
    if isinstance(value, str):
        try:
            return int(datetime.fromisoformat(value.replace("Z", "+00:00")).timestamp())
        except (ValueError, OverflowError, OSError):
            pass
    return None


def label(value, fallback="", limit=160):
    if not isinstance(value, str):
        return fallback
    safe = "".join(ch for ch in value if ch.isprintable()).strip()
    return safe[:limit] or fallback


@dataclass(frozen=True)
class Metric:
    title: str
    scope: str = "account"
    unit: str = "%"
    used: float | None = None
    limit: float | None = None
    remaining: float | None = None
    reset_at: int | None = None
    kind: str = "unknown"
    note: str = ""
    valid_until: float | None = None
    observed_at: float | None = None

    def __post_init__(self):
        if self.kind not in {
            "quota",
            "usage",
            "unknown",
            "unlimited",
            "context",
            "catalog",
        }:
            raise ValueError("Invalid metric type")
        for value in (self.used, self.limit, self.remaining):
            if value is not None and num(value) is None:
                raise ValueError("Invalid metric number")

    @property
    def remaining_percent(self):
        if (
            self.kind not in ("quota", "context")
            or self.remaining is None
            or self.limit is None
            or self.limit <= 0
        ):
            return None
        return min(100.0, max(0.0, 100.0 * self.remaining / self.limit))

    def expired(self, now=None):
        now = time.time() if now is None else now
        return any(deadline is not None and deadline <= now for deadline in (self.reset_at, self.valid_until))

    @classmethod
    def percent(cls, title, scope, used, reset=None, kind="quota", note=""):
        n = num(used)
        if n is None:
            return cls(title, scope, kind="unknown", note=note)
        return cls(
            title,
            scope,
            "%",
            n,
            100.0,
            max(0.0, 100.0 - n),
            timestamp(reset),
            kind,
            note,
        )


@dataclass(frozen=True)
class ModelRow:
    provider: str
    model: str
    status: str = "catalog"
    note: str = "Quota not exposed"
    provider_id: str = ""


@dataclass(frozen=True)
class Snapshot:
    provider: str
    status: str
    source: str
    observed_at: float = field(default_factory=time.time)
    metrics: tuple[Metric, ...] = ()
    models: tuple[ModelRow, ...] = ()
    note: str = ""
    stale: bool = False
    active_model: str = ""
    plan: str = ""

    def to_dict(self):
        return asdict(self)

    @classmethod
    def from_dict(cls, value):
        if not isinstance(value, dict):
            raise ValueError("Invalid cached snapshot")
        return cls(
            provider=label(value.get("provider"), "unknown"),
            status=label(value.get("status"), "unknown"),
            source=label(value.get("source"), "cache"),
            observed_at=num(value.get("observed_at")) or 0,
            metrics=tuple(Metric(**row) for row in value.get("metrics", [])[:200]),
            models=tuple(ModelRow(**row) for row in value.get("models", [])[:3000]),
            note=label(value.get("note"), "", 400),
            stale=bool(value.get("stale")),
            active_model=label(value.get("active_model")),
            plan=label(value.get("plan")),
        )

    def as_stale(self, note):
        return replace(self, status="stale", stale=True, note=note)


def unavailable(provider, source, note, status="unavailable"):
    return Snapshot(provider, status, source, note=note)
