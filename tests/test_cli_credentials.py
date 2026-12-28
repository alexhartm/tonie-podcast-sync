"""Tests for loading Tonie Cloud credentials from settings and environment variables."""

import runpy
from unittest import mock

import pytest

from tonie_podcast_sync import cli, config


@pytest.fixture
def settings(tmp_path, monkeypatch):
    monkeypatch.setenv("HOME", str(tmp_path))
    monkeypatch.setenv("USERPROFILE", str(tmp_path))
    for key in ("TPS_TONIE_CLOUD_ACCESS", "TPS_TONIE_CLOUD_ACCESS__USERNAME", "TPS_TONIE_CLOUD_ACCESS__PASSWORD"):
        monkeypatch.delenv(key, raising=False)
    return runpy.run_path(config.__file__)["settings"]


def test_credentials_are_read_from_double_underscore_env_vars(tmp_path, monkeypatch, settings):
    """The env var names in the error message must be the ones dynaconf reads."""
    monkeypatch.setenv("TPS_TONIE_CLOUD_ACCESS__USERNAME", "user")
    monkeypatch.setenv("TPS_TONIE_CLOUD_ACCESS__PASSWORD", "pass")

    with mock.patch.object(cli, "settings", settings), mock.patch.object(cli, "ToniePodcastSync") as tps:
        cli._create_tonie_podcast_sync()

    tps.assert_called_once_with("user", "pass")
    assert not (tmp_path / ".toniepodcastsync").exists()


def test_missing_credentials_print_hint_instead_of_raising(tmp_path, monkeypatch, settings):
    """Without credentials, the CLI prints a hint naming the env vars and returns None."""
    (tmp_path / ".secrets.toml").write_text(
        '[tonie_cloud_access]\nusername = "unrelated"\npassword = "unrelated"\n',
        encoding="utf-8",
    )
    monkeypatch.chdir(tmp_path)

    with (
        mock.patch.object(cli, "settings", settings),
        mock.patch.object(cli, "_console") as console,
        mock.patch.object(cli, "ToniePodcastSync") as tps,
    ):
        assert cli._create_tonie_podcast_sync() is None

    tps.assert_not_called()
    message = console.print.call_args.args[0]
    assert "TPS_TONIE_CLOUD_ACCESS__USERNAME" in message
    assert "TPS_TONIE_CLOUD_ACCESS__PASSWORD" in message


def test_reads_existing_configuration(tmp_path, settings):
    directory = tmp_path / ".toniepodcastsync"
    directory.mkdir()
    (directory / "settings.toml").write_text('[creative_tonies.test]\npodcast = "feed.xml"\n', encoding="utf-8")
    (directory / ".secrets.toml").write_text(
        '[tonie_cloud_access]\nusername = "user"\npassword = "pass"\n',
        encoding="utf-8",
    )

    with mock.patch.object(cli, "settings", settings), mock.patch.object(cli, "ToniePodcastSync") as tps:
        cli._create_tonie_podcast_sync()

    tps.assert_called_once_with("user", "pass")
    assert settings.CREATIVE_TONIES.test.podcast == "feed.xml"
