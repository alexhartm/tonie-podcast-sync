"""Compatibility for v3 callers using Podcast.feed and epList."""

from __future__ import annotations

import time

import requests

from .domain import EpisodeSorting, SelectionPolicy, candidates, folded
from .feeds import duration, parse_feed


class Episode:
    def __init__(self, podcast: str, raw: dict, url: str = "", volume_adjustment: int = 0):
        self.podcast, self.raw, self.url = podcast, raw, url
        self.volume_adjustment = volume_adjustment
        self.title, self.guid = raw["title"], raw.get("id") or url
        self.published, self.published_parsed = raw.get("published", ""), raw.get("published_parsed")
        self.duration_str = raw.get("itunes_duration", "0")
        self.duration_sec = duration(self.duration_str) or 0
        self.pinned = False


class Podcast:
    def __init__(
        self,
        url: str,
        episode_sorting=EpisodeSorting.BY_DATE_NEWEST_FIRST,
        volume_adjustment=0,
        episode_min_duration_sec=0,
        episode_max_duration_sec=5400,
        excluded_title_strings=None,
        pinned_episode_names=None,
        included_title_strings=None,
    ):
        self.url = url
        self.volume_adjustment = volume_adjustment
        self.epSorting = EpisodeSorting(episode_sorting)
        self.policy = SelectionPolicy(
            self.epSorting,
            episode_min_duration_sec,
            episode_max_duration_sec,
            tuple(excluded_title_strings or ()),
            tuple(pinned_episode_names or ()),
            tuple(included_title_strings or ()),
        )
        self.refresh_feed()

    def refresh_feed(self):
        with requests.Session() as session:
            self.snapshot, self.feed = parse_feed(self.url, session, time.monotonic() + 120)
        self.title = self.snapshot.title
        self.sort_episodes()

    def sort_episodes(self):
        items = {e.get("id") or e.enclosures[0].href: e for e in self.feed.entries if e.get("id") or e.enclosures}
        self.epList = []
        for ep in candidates(self.snapshot.episodes, self.policy):
            legacy = Episode(self.title, items.get(ep.guid) or items[ep.url], ep.url, self.volume_adjustment)
            legacy.pinned = any(folded(s) in folded(ep.title) for s in self.policy.pinned_titles)
            self.epList.append(legacy)
