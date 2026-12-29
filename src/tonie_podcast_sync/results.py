"""Stable, credential-free reporting shared by CLI and library."""

from __future__ import annotations

import json
from dataclasses import asdict, dataclass, field
from datetime import UTC, datetime
from enum import StrEnum
from importlib.metadata import version
from pathlib import Path

from .content import TonieContent
from .diagnostics import ErrorInfo
from .domain import SyncPlan, TonieSnapshot
from .feeds import FeedSnapshot
from .state import atomic_write


class Status(StrEnum):
    UNCHANGED = "unchanged"
    PLANNED = "planned"
    UPDATED = "updated"
    DEGRADED = "degraded"
    PENDING = "pending"
    UNKNOWN = "unknown"
    FAILED = "failed"


def describe(target: TonieSnapshot) -> dict:
    return {
        "id": target.id,
        "name": target.name,
        "household": target.household_name,
        "updated": target.updated,
        "processing": target.processing,
        "errors": [r if r in ("wrongFormat", "tooLong", "unknownError") else "unknown" for r in target.errors],
        "chapters": [{"id": c.id, "title": c.title, "seconds": c.seconds} for c in target.chapters],
    }


@dataclass(frozen=True)
class SyncResult:
    tonie_id: str
    status: Status
    reason: str = ""
    snapshot: TonieSnapshot | None = None
    plan: SyncPlan | None = None
    feed: FeedSnapshot | None = None
    expected: list[dict] = field(default_factory=list, repr=False)
    content: TonieContent | None = None
    error: ErrorInfo | None = None
    uploads: int = 0
    fallback: bool = False
    local_errors: tuple[str, ...] = ()

    @property
    def planned_seconds(self) -> int | None:
        return sum(e.seconds for e in self.plan.entries) if self.plan else None

    @property
    def reused_chapters(self) -> int:
        return sum(e.chapter is not None for e in self.plan.entries) if self.plan else 0

    @property
    def ok(self) -> bool:
        return self.status in {Status.UNCHANGED, Status.PLANNED, Status.UPDATED, Status.DEGRADED}

    def as_dict(self):
        return {
            "id": self.tonie_id,
            "status": self.status.value,
            "reason": self.reason,
            "error": asdict(self.error) if self.error else None,
            "fallback": self.fallback,
            "local_errors": list(self.local_errors),
            "uploads": self.uploads,
            "planned_seconds": self.planned_seconds,
            "reused_chapters": self.reused_chapters,
            "observed": describe(self.snapshot) if self.snapshot else None,
            "desired": [{"title": e.title, "reuse": bool(e.chapter), "seconds": e.seconds} for e in self.plan.entries]
            if self.plan
            else [],
        }


@dataclass(frozen=True)
class RunReport:
    results: tuple[SyncResult, ...]
    cloud_requests: int
    duration_seconds: float = 0
    uploads: int = 0
    finished_at: str = field(default_factory=lambda: datetime.now(UTC).isoformat())

    @property
    def content(self) -> dict[str, TonieContent]:
        return {r.tonie_id: r.content for r in self.results if r.content}

    def write_json(self, path: Path) -> None:
        atomic_write(path, json.dumps(self.as_dict(), ensure_ascii=False).encode())

    @property
    def exit_code(self) -> int:
        return int(not self.results or any(not r.ok or r.local_errors for r in self.results))

    def as_dict(self):
        return {
            "schema": 1,
            "version": version("tonie-podcast-sync"),
            "finished_at": self.finished_at,
            "duration_seconds": self.duration_seconds,
            "uploads": self.uploads,
            "targets": len(self.results),
            "verified": sum(r.ok and r.status != Status.PLANNED for r in self.results),
            "failed": sum(r.status in {Status.FAILED, Status.UNKNOWN} for r in self.results),
            "pending": sum(r.status == Status.PENDING for r in self.results),
            "reused_chapters": sum(r.reused_chapters for r in self.results if r.ok and r.status != Status.PLANNED),
            "cloud_requests": self.cloud_requests,
            "exit_code": self.exit_code,
            "results": [r.as_dict() for r in self.results],
        }
