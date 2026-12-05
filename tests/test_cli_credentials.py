"""Tests for loading Tonie Cloud credentials from settings and environment variables."""

from unittest import mock

from dynaconf import Dynaconf

from tonie_podcast_sync import cli


def _settings_from_env(tmp_path, monkeypatch, env: dict[str, str]) -> Dynaconf:
    for key, value in env.items():
        monkeypatch.setenv(key, value)
    return Dynaconf(envvar_prefix="TPS", root_path=str(tmp_path), settings_files=["settings.toml"])


def test_credentials_are_read_from_double_underscore_env_vars(tmp_path, monkeypatch):
    """The env var names in the error message must be the ones dynaconf reads."""
    settings = _settings_from_env(
        tmp_path,
        monkeypatch,
        {"TPS_TONIE_CLOUD_ACCESS__USERNAME": "user", "TPS_TONIE_CLOUD_ACCESS__PASSWORD": "pass"},
    )

    with mock.patch.object(cli, "settings", settings), mock.patch.object(cli, "ToniePodcastSync") as tps:
        cli._create_tonie_podcast_sync()

    tps.assert_called_once_with("user", "pass")


def test_missing_credentials_print_hint_instead_of_raising(tmp_path, monkeypatch):
    """Without credentials, the CLI prints a hint naming the env vars and returns None."""
    monkeypatch.delenv("TPS_TONIE_CLOUD_ACCESS__USERNAME", raising=False)
    monkeypatch.delenv("TPS_TONIE_CLOUD_ACCESS__PASSWORD", raising=False)
    settings = _settings_from_env(tmp_path, monkeypatch, {})

    with mock.patch.object(cli, "settings", settings), mock.patch.object(cli, "_console") as console:
        assert cli._create_tonie_podcast_sync() is None

    message = console.print.call_args.args[0]
    assert "TPS_TONIE_CLOUD_ACCESS__USERNAME" in message
    assert "TPS_TONIE_CLOUD_ACCESS__PASSWORD" in message
