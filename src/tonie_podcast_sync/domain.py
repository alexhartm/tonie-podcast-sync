"""Immutable inputs and ordered chapter plans. No network or filesystem access."""

from __future__ import annotations

import hashlib
import math
import unicodedata
from collections import Counter
from dataclasses import dataclass, field
from enum import StrEnum
from functools import cached_property
from random import shuffle
from urllib.parse import urlsplit


class EpisodeSorting(StrEnum):
    BY_DATE_NEWEST_FIRST = "by_date_newest_first"
    BY_DATE_OLDEST_FIRST = "by_date_oldest_first"
    RANDOM = "random"


class SyncMode(StrEnum):
    REPLACE = "replace"
    APPEND = "append"


@dataclass(frozen=True)
class SelectionPolicy:
    sorting: EpisodeSorting = EpisodeSorting.BY_DATE_NEWEST_FIRST
    min_duration: int = 0
    max_duration: int = 5400
    excluded_titles: tuple[str, ...] = ()
    pinned_titles: tuple[str, ...] = ()
    included_titles: tuple[str, ...] = ()

    def __post_init__(self):
        EpisodeSorting(self.sorting)
        if (
            type(self.min_duration) is not int
            or type(self.max_duration) is not int
            or not 0 <= self.min_duration <= self.max_duration
        ):
            raise ValueError("Invalid episode duration limits")
        for key in ("excluded_titles", "pinned_titles", "included_titles"):
            values = getattr(self, key)
            if not isinstance(values, tuple | list) or not all(isinstance(s, str) and s.strip() for s in values):
                raise ValueError("Expected a list of non-empty titles")
            object.__setattr__(self, key, tuple(values))


@dataclass(frozen=True)
class PodcastSource:
    url: str = field(repr=False)
    max_minutes: int = 90
    selection: SelectionPolicy = SelectionPolicy()

    def __post_init__(self):
        if (
            not isinstance(self.url, str)
            or not self.url.strip()
            or type(self.max_minutes) is not int
            or not 1 <= self.max_minutes <= 90
        ):
            raise ValueError("Check podcast and maximum_length (1-90 minutes)")


@dataclass(frozen=True)
class SyncJob:
    tonie_id: str
    feed_url: str = field(default="", repr=False)
    max_minutes: int = 90
    selection: SelectionPolicy = SelectionPolicy()
    mode: SyncMode = SyncMode.REPLACE
    volume_db: int = 0
    sources: tuple[PodcastSource, ...] = ()

    def __post_init__(self):
        SyncMode(self.mode)
        if not self.tonie_id or type(self.max_minutes) is not int or not 1 <= self.max_minutes <= 90:
            raise ValueError("Missing target, feed or invalid maximum length")
        if bool(self.feed_url) == bool(self.sources):
            raise ValueError("Specify either podcast or sources")
        object.__setattr__(self, "sources", tuple(self.sources))
        if len({s.url for s in self.inputs}) != len(self.inputs):
            raise ValueError("Duplicate podcast source")
        if type(self.volume_db) is not int:
            raise ValueError("Volume must be an integer")

    @cached_property
    def inputs(self) -> tuple[PodcastSource, ...]:
        return self.sources or (PodcastSource(self.feed_url, self.max_minutes, self.selection),)


def digest(*parts: str) -> str:
    return hashlib.sha256("\0".join(parts).encode()).hexdigest()


def folded(text: str) -> str:
    return unicodedata.normalize("NFD", text.casefold())


@dataclass(frozen=True)
class Episode:
    guid: str
    title: str
    published: str
    timestamp: int
    url: str = field(repr=False)
    seconds: int | None
    description: str = ""
    source: str = field(default="", repr=False)

    @property
    def label(self) -> str:
        title = f"{self.title} ({self.published})"
        return title if len(title) <= 128 else f"{title[:115]}…{digest(self.guid)[:12]}"

    def identity(self, job: SyncJob) -> str:
        return digest(self.source or job.feed_url, self.guid)

    def legacy_key(self, job: SyncJob) -> str:
        return digest(self.source or job.feed_url, self.guid, str(job.volume_db))

    def key(self, job: SyncJob) -> str:
        # Enclosure query parameters often carry short-lived signatures.
        return digest(self.legacy_key(job), urlsplit(self.url)._replace(query="", fragment="").geturl())


@dataclass(frozen=True)
class Chapter:
    id: str
    title: str
    seconds: float
    file: str = field(repr=False)
    data: dict = field(default_factory=dict, repr=False)
    kind: str = "file"
    original_data: object = field(default=None, repr=False)

    def payload(self) -> dict:
        body = {"id": self.id, "file": self.file, "title": self.title, "type": self.kind}
        data = self.original_data if self.original_data is not None else self.data
        return {**body, "additionalData": data} if data else body


@dataclass(frozen=True)
class TonieSnapshot:
    id: str
    household: str
    name: str
    chapters: tuple[Chapter, ...]
    processing: bool = False
    errors: tuple[str, ...] = ()
    seconds_remaining: float = 5400
    chapters_remaining: int = 250
    updated: str | None = None
    image: str = ""
    household_name: str = ""


@dataclass(frozen=True)
class Entry:
    chapter: Chapter | None
    episode: Episode | None
    seconds: int

    @property
    def title(self) -> str:
        if self.chapter:
            return self.chapter.title
        if not self.episode:
            raise ValueError("Missing episode")
        return self.episode.label


@dataclass(frozen=True)
class SyncPlan:
    target: TonieSnapshot
    entries: tuple[Entry, ...]

    @property
    def changed(self) -> bool:
        return tuple(e.chapter for e in self.entries) != self.target.chapters

    @property
    def downloads(self) -> tuple[Episode, ...]:
        return tuple(e.episode for e in self.entries if e.episode and not e.chapter)


def allowed(ep: Episode, policy: SelectionPolicy) -> bool:
    title = folded(ep.title)
    if any(folded(s) in title for s in policy.pinned_titles):
        return True
    if policy.included_titles and not any(folded(s) in title for s in policy.included_titles):
        return False
    return (ep.seconds is None or policy.min_duration <= ep.seconds <= policy.max_duration) and not any(
        folded(s) in title for s in policy.excluded_titles
    )


def candidates(episodes: tuple[Episode, ...], policy: SelectionPolicy) -> list[Episode]:
    pins, regular = [], []
    seen = set()
    for ep in episodes:
        if ep.guid in seen:
            continue
        seen.add(ep.guid)
        title = folded(ep.title)
        if any(folded(s) in title for s in policy.pinned_titles):
            pins.append(ep)
        elif allowed(ep, policy):
            regular.append(ep)
    if policy.sorting == EpisodeSorting.RANDOM:
        shuffle(regular)
    else:
        for group in (pins, regular):
            group.sort(key=lambda e: e.timestamp, reverse=policy.sorting == EpisodeSorting.BY_DATE_NEWEST_FIRST)
    return pins + regular


def plan_sync(job: SyncJob, target: TonieSnapshot, ordered: list[Episode], *, filling: bool = False) -> SyncPlan:
    """Replan after probing or failed downloads using the same candidate order."""
    append = job.mode == SyncMode.APPEND
    entries: list[Entry] = []
    budget = job.max_minutes * 60
    slots = 250
    if append:
        entries = [Entry(c, None, math.ceil(c.seconds)) for c in target.chapters]
        budget = min(budget, math.floor(target.seconds_remaining), 5400 - sum(e.seconds for e in entries))
        slots = min(target.chapters_remaining, 250 - len(entries))

    labels = Counter(folded(e.label) for e in ordered)
    existing = {c.data.get("tps"): c for c in target.chapters if isinstance(c.data.get("tps"), str)}
    present = {c.data.get("episode") for c in target.chapters if isinstance(c.data.get("episode"), str)}
    legacy = {folded(c.title): c for c in target.chapters if "tps" not in c.data}
    counts = Counter(folded(c.title) for c in target.chapters)
    used = set()
    limits = {s.url: s.max_minutes * 60 for s in job.inputs}
    remaining = limits.copy()
    for ep in ordered:
        if slots <= 0 or budget <= 0:
            break
        source = ep.source or job.feed_url
        if append and ep.identity(job) in present:
            continue
        chapter = existing.get(ep.key(job)) or existing.get(ep.legacy_key(job))
        label = folded(ep.label)
        if not append and not chapter and not job.volume_db and labels[label] == counts[label] == 1:
            chapter = legacy.get(label)
        if chapter and (append or chapter.id in used):
            continue
        if chapter:
            used.add(chapter.id)
        seconds = math.ceil(chapter.seconds) if chapter else ep.seconds
        if seconds and seconds > min(limits[source], job.max_minutes * 60):
            continue
        available = min(budget, remaining[source])
        if available <= 0 or (seconds and seconds > available):
            if not append and not filling:
                remaining[source] = 0
            continue
        # Unknown length reserves the remaining budget until measured.
        entries.append(Entry(chapter, ep, seconds or available))
        budget -= seconds or available
        remaining[source] -= seconds or available
        slots -= 1
    return SyncPlan(target, tuple(entries))
