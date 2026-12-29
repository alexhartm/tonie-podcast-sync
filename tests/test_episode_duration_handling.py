from tonie_podcast_sync.podcast import Episode


def test_legacy_duration_formats_and_unknown_length():
    assert Episode("feed", {"title": "missing"}).duration_str == "0"
    for raw, seconds in [("", 0), ("bad", 0), ("1::2", 0), ("30", 30), ("5:30", 330), ("1:05:30", 3930)]:
        assert Episode("feed", {"title": "episode", "itunes_duration": raw}).duration_sec == seconds
