from dataclasses import replace
from itertools import permutations

import pytest
from hypothesis import given
from hypothesis import strategies as st

from tonie_podcast_sync.domain import (
    Chapter,
    Episode,
    EpisodeSorting,
    SelectionPolicy,
    SyncJob,
    SyncMode,
    TonieSnapshot,
    candidates,
    plan_sync,
)
from tonie_podcast_sync.preparation import avoid_repeat

job = SyncJob("a", "https://example.test/rss")
target = TonieSnapshot("a", "h", "A", ())


def episode(n, length=600):
    return Episode(str(n), str(n), "today", n, "https://example.test/audio", length)


def chapter(ep):
    return Chapter(ep.guid, ep.label, ep.seconds, "opaque")


@given(st.lists(st.integers(1, 6000), max_size=300), st.integers(1, 90))
def test_caps_and_order(lengths, minutes):
    episodes = [episode(i, length) for i, length in enumerate(lengths)]
    plan = plan_sync(replace(job, max_minutes=minutes), target, episodes)
    assert sum(e.seconds for e in plan.entries) <= minutes * 60
    assert len(plan.entries) <= 250
    assert list(plan.downloads) == sorted(plan.downloads, key=lambda e: e.timestamp)


def test_chapter_cap():
    assert len(plan_sync(job, target, [episode(i, 1) for i in range(300)]).entries) == 250


def test_skip_long_episode_but_stop_on_cumulative_limit():
    episodes = [episode(i, s) for i, s in enumerate([5500, 3600, 2000, 100])]
    assert plan_sync(job, target, episodes).downloads == (episodes[1],)


def test_pins_bypass_filters_but_not_cloud_limits():
    policy = SelectionPolicy(min_duration=300, pinned_titles=("1",), excluded_titles=("1",))
    eps = (episode(2), episode(1, 20), episode(11, 5600))
    ordered = candidates(eps, policy)
    assert plan_sync(job, target, ordered).downloads == (eps[1], eps[0])


def test_append_respects_remaining_capacity_and_preserves_old_chapters():
    a, b, c = episode(0), episode(1), episode(2, 300)
    current = replace(target, chapters=(chapter(a),), seconds_remaining=400)
    plan = plan_sync(replace(job, mode=SyncMode.APPEND), current, [a, b, c])
    assert plan.entries[0].chapter == chapter(a)
    assert plan.downloads == (c,)


def test_budget_change_and_reorder_do_not_reupload():
    a, b = episode(0), episode(1)
    current = replace(target, chapters=(chapter(a), chapter(b)))
    assert not plan_sync(job, current, [a, b]).changed
    for plan in (plan_sync(job, current, [b, a]), plan_sync(replace(job, max_minutes=10), current, [a, b])):
        assert plan.changed
        assert not plan.downloads
    assert plan_sync(replace(job, volume_db=2), current, [a, b]).downloads == (a, b)


@pytest.mark.parametrize("pins", [(), ("0",)])
def test_random_avoids_first_unpinned_repeat(pins):
    eps = tuple(episode(n) for n in range(5))
    policy = SelectionPolicy(EpisodeSorting.RANDOM, pinned_titles=pins)
    current = replace(target, chapters=tuple(map(chapter, eps)))
    configured = replace(job, selection=policy)
    for regular in permutations(eps[len(pins) :]):
        pool = [*eps[: len(pins)], *regular]
        order = [e.episode for e in avoid_repeat(configured, current, pool).entries]
        assert order[len(pins)] != eps[len(pins)]
        if pins:
            assert order[0] == eps[0]


def test_ambiguous_titles_are_not_reused():
    a = episode(0)
    b = replace(a, guid="other")
    current = replace(target, chapters=(chapter(a),))
    assert plan_sync(job, current, [a, b]).downloads == (a, b)
    assert len(replace(a, title="a" * 300).label) == 128
