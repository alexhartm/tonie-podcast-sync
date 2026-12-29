from tonie_podcast_sync import toniepodcastsync


def test_console_defaults_and_explicit_overrides(monkeypatch):
    for container in (False, True):
        monkeypatch.setattr(toniepodcastsync, "is_running_in_container", lambda value=container: value)
        monkeypatch.delenv("TPS_SOFT_WRAP", raising=False)
        assert toniepodcastsync.make_console().soft_wrap is not container
        monkeypatch.setenv("TPS_SOFT_WRAP", "FaLsE")
        assert not toniepodcastsync.make_console().soft_wrap
        monkeypatch.setenv("TPS_SOFT_WRAP", "true")
        assert toniepodcastsync.make_console().soft_wrap
