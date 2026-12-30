from pathlib import Path

import pytest

from tonie_podcast_sync.podcast import EpisodeSorting, Podcast


def test_refresh_does_not_duplicate_entries():
    podcast = Podcast(str(Path(__file__).parent / "res" / "diemaus.xml"))
    podcast.refresh_feed()
    assert len(podcast.epList) == 47


@pytest.mark.parametrize(
    ("feed", "title", "length"),
    [
        (str(Path(__file__).parent / "res" / "sandmann.xml"), "Unser Sandmännchen", 67),
        (str(Path(__file__).parent / "res" / "kakadu.xml"), "Kakadu - Der Kinderpodcast", 51),
        (str(Path(__file__).parent / "res" / "true_crime.xml"), "Crime Junkie", 6),
        (str(Path(__file__).parent / "res" / "pumuckl.xml"), "Pumuckl - Der Hörspiel-Klassiker", 15),
        (str(Path(__file__).parent / "res" / "diemaus.xml"), "Die Maus zum Hören", 47),
    ],
)
def test_legacy_feed_and_default_order(feed, title, length):
    podcast = Podcast(feed)
    assert podcast.title == title
    assert len(podcast.epList) == length
    dates = [ep.published_parsed for ep in podcast.epList]
    assert dates == sorted(dates, reverse=True)


def test_legacy_oldest_first_and_random_preserve_all_episodes():
    feed = str(Path(__file__).parent / "res" / "diemaus.xml")
    oldest = Podcast(feed, episode_sorting=EpisodeSorting.BY_DATE_OLDEST_FIRST)
    dates = [ep.published_parsed for ep in oldest.epList]
    assert dates == sorted(dates)
    random = Podcast(feed, episode_sorting=EpisodeSorting.RANDOM)
    assert sorted(e.guid for e in random.epList) == sorted(e.guid for e in oldest.epList)


def test_legacy_filters_and_pins_together():
    feed = str(Path(__file__).parent / "res" / "kakadu.xml")
    original = Podcast(feed).epList
    pins = ("schildkröten", "schmetterlinge")
    excluded = ("update:", "vögel")
    for sorting in EpisodeSorting:
        podcast = Podcast(
            feed,
            episode_sorting=sorting,
            pinned_episode_names=pins,
            excluded_title_strings=(*excluded, *pins),
            episode_min_duration_sec=900,
            episode_max_duration_sec=1800,
        )
        first, rest = podcast.epList[:2], podcast.epList[2:]
        assert all(e.pinned for e in first)
        assert all(any(name in e.title.casefold() for e in first) for name in pins)
        expected = [
            e.guid
            for e in original
            if 900 <= e.duration_sec <= 1800 and not any(word in e.title.casefold() for word in (*pins, *excluded))
        ]
        actual = [e.guid for e in rest]
        assert expected and sorted(actual) == sorted(expected)
        if sorting == EpisodeSorting.BY_DATE_NEWEST_FIRST:
            assert actual == expected
        elif sorting == EpisodeSorting.BY_DATE_OLDEST_FIRST:
            assert actual == expected[::-1]
