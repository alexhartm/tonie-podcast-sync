"""Dashboard data, free of upload handles, media URLs and credentials."""

import json
from dataclasses import asdict, dataclass
from datetime import UTC, datetime
from pathlib import Path

from .domain import SyncJob, TonieSnapshot, digest
from .feeds import FeedSnapshot
from .state import atomic_write


@dataclass(frozen=True)
class SyncedChapter:
    id: str
    title: str
    seconds: float
    episode_title: str = ""
    published: str = ""
    description: str = ""


@dataclass(frozen=True)
class TonieContent:
    id: str
    name: str
    image: str
    cover: str
    updated: str | None
    observed_at: str
    chapters: tuple[SyncedChapter, ...]


def content_path(directory: Path, key: str) -> Path:
    return directory / "content" / f"{digest(key)}.json"


def cached(directory: Path | None, key: str) -> TonieContent | None:
    if not directory:
        return None
    try:
        raw = json.loads(content_path(directory, key).read_bytes())
        if raw.pop("schema") != 1 or raw["id"] != key:
            return None
        raw["chapters"] = tuple(SyncedChapter(**c) for c in raw["chapters"])
        return TonieContent(**raw)
    except (OSError, ValueError, TypeError, KeyError, AttributeError):
        return None


def read_content(directory: Path, tonie_ids: list[str]) -> dict[str, TonieContent]:
    """Load verified snapshots without credentials or network access."""
    return {key: item for key in tonie_ids if (item := cached(directory, key))}


def content(
    target: TonieSnapshot, directory: Path | None, job: SyncJob | None = None, feed: FeedSnapshot | None = None
) -> TonieContent:
    old = cached(directory, target.id)
    previous = {(c.id, c.title): c for c in old.chapters} if old else {}
    by_key = {}
    titles = {}
    if feed and job:
        for ep in feed.episodes:
            by_key[ep.key(job)] = by_key[ep.legacy_key(job)] = ep
            titles[ep.label] = None if ep.label in titles else ep
    chapters = []
    for c in target.chapters:
        key = c.data.get("tps")
        ep = by_key.get(key) if isinstance(key, str) else titles.get(c.title)
        earlier = previous.get((c.id, c.title))
        if ep:
            item = SyncedChapter(c.id, c.title, c.seconds, ep.title, ep.published, ep.description)
        elif earlier:
            item = SyncedChapter(
                c.id, c.title, c.seconds, earlier.episode_title, earlier.published, earlier.description
            )
        else:
            item = SyncedChapter(c.id, c.title, c.seconds)
        chapters.append(item)
    return TonieContent(
        target.id,
        target.name,
        target.image,
        (feed.cover if feed else "") or (old.cover if old else ""),
        target.updated,
        datetime.now(UTC).isoformat(),
        tuple(chapters),
    )


def save_content(directory: Path, result: TonieContent) -> None:
    atomic_write(content_path(directory, result.id), json.dumps({"schema": 1, **asdict(result)}).encode())
