"""Fetch each feed once per run and normalize RSS metadata."""

from __future__ import annotations

import calendar
import hashlib
import json
from dataclasses import dataclass
from io import BytesIO
from pathlib import Path
from urllib.parse import urlsplit

import feedparser
import requests

from .domain import Episode, digest
from .media import MediaError, fetch
from .state import atomic_write


def duration(value: str) -> int | None:
    parts = str(value).strip().split(":")
    if not 1 <= len(parts) <= 3 or not all(p.isdecimal() and len(p) <= 8 for p in parts):
        return None
    return sum(int(p) * 60**i for i, p in enumerate(reversed(parts))) or None


@dataclass(frozen=True)
class FeedSnapshot:
    title: str
    episodes: tuple[Episode, ...]
    cover: str


def _remote(source: str, session: requests.Session, deadline: float, cache: Path | None):
    validators = {}
    cached = b""
    if cache:
        cache = cache / digest(source)
        try:
            header, cached = cache.read_bytes().split(b"\n", 1)
            metadata = json.loads(header)
            if hashlib.sha256(cached).hexdigest() == metadata["checksum"]:
                validators = metadata["validators"]
        except (OSError, KeyError, ValueError, TypeError):
            validators = {}
    buf = BytesIO()
    response = fetch(session, source, buf, 16 * 1024**2, deadline, validators, feed=True)
    data = cached if response.status_code == 304 else buf.getvalue()
    raw = feedparser.parse(
        BytesIO(data), response_headers={"content-location": source, "content-type": "application/xml"}
    )
    if cache and response.status_code == 200 and not raw.bozo and raw.entries:
        validators = {
            key: response.headers[name]
            for key, name in [("If-None-Match", "ETag"), ("If-Modified-Since", "Last-Modified")]
            if name in response.headers
        }
        if validators:
            header = json.dumps({"validators": validators, "checksum": hashlib.sha256(data).hexdigest()}).encode()
            atomic_write(cache, header + b"\n" + data)
    return raw


def parse_feed(source: str, session: requests.Session, deadline: float, cache: Path | None = None):
    if urlsplit(source).scheme in {"http", "https"}:
        raw = _remote(source, session, deadline, cache)
    else:
        with Path(source).open("rb") as f:
            raw = feedparser.parse(f)
    if raw.bozo:
        raise MediaError("FEED_INVALID_XML")
    if not raw.entries:
        raise MediaError("FEED_EMPTY")
    episodes = []
    for item in raw.entries:
        url = next((link.get("href") for link in item.get("links", []) if link.get("rel") == "enclosure"), None)
        url = url or item.get("id", "")
        if not item.get("title") or urlsplit(url).scheme not in {"http", "https"}:
            continue
        published = item.get("published_parsed") or item.get("updated_parsed")
        description = next((c["value"] for c in item.get("content", []) if c.get("value")), item.get("summary", ""))
        episodes.append(
            Episode(
                item.get("id") or urlsplit(url)._replace(query="", fragment="").geturl(),
                item.title,
                item.get("published", ""),
                calendar.timegm(published) if published else 0,
                url,
                duration(item.get("itunes_duration", "")),
                description,
                source,
            )
        )
    if not episodes:
        raise MediaError("FEED_NO_USABLE_EPISODES")
    feed = FeedSnapshot(raw.feed.get("title", ""), tuple(episodes), raw.feed.get("image", {}).get("href", ""))
    return feed, raw
