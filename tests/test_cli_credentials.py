"""Credential discovery on fresh and existing installations."""

import os

import pytest
import responses
from typer.testing import CliRunner

from tonie_podcast_sync import cli, config


@pytest.fixture(autouse=True)
def isolated_home(tmp_path, monkeypatch):
    monkeypatch.setenv("HOME", str(tmp_path))
    monkeypatch.setenv("USERPROFILE", str(tmp_path))
    for key in list(os.environ):
        if key.startswith(("TPS_", "TONIE_")) or key == "XDG_CONFIG_HOME":
            monkeypatch.delenv(key)


def test_credentials_are_read_from_double_underscore_env_vars(tmp_path, monkeypatch):
    monkeypatch.setenv("TPS_TONIE_CLOUD_ACCESS__USERNAME", "user")
    monkeypatch.setenv("TPS_TONIE_CLOUD_ACCESS__PASSWORD", "pass")
    assert config.credentials(config.load()) == ("user", "pass")
    assert not (tmp_path / ".toniepodcastsync").exists()


def test_missing_credentials_print_hint_instead_of_raising(tmp_path, monkeypatch):
    (tmp_path / ".secrets.toml").write_text(
        '[tonie_cloud_access]\nusername = "unrelated"\npassword = "unrelated"\n',
        encoding="utf-8",
    )
    monkeypatch.chdir(tmp_path)
    with responses.RequestsMock() as http:
        result = CliRunner().invoke(cli.app, ["list-tonies"])
        assert not http.calls
    assert result.exit_code == 1
    assert "TPS_TONIE_CLOUD_ACCESS__USERNAME" in result.output
    assert "TPS_TONIE_CLOUD_ACCESS__PASSWORD" in result.output


def test_reads_existing_configuration(tmp_path):
    directory = tmp_path / ".toniepodcastsync"
    directory.mkdir()
    (directory / "settings.toml").write_text('[creative_tonies.test]\npodcast = "feed.xml"\n', encoding="utf-8")
    (directory / ".secrets.toml").write_text(
        '[tonie_cloud_access]\nusername = "user"\npassword = "pass"\n',
        encoding="utf-8",
    )
    settings = config.load()
    assert config.credentials(settings) == ("user", "pass")
    assert config.jobs(settings)[0].feed_url == "feed.xml"
