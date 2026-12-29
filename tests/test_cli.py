import json
from pathlib import Path

import pytest
from typer.testing import CliRunner

from tonie_podcast_sync import SyncMode, config
from tonie_podcast_sync.cli import app
from tonie_podcast_sync.cloud import Inventory
from tonie_podcast_sync.domain import TonieSnapshot


@pytest.mark.parametrize("xdg", [None, "", "relative", "absolute"])
def test_config_precedence_and_no_mixed_credentials(tmp_path, monkeypatch, xdg):
    monkeypatch.setattr(Path, "home", lambda: tmp_path)
    monkeypatch.delenv("TPS_CONFIG_DIR", raising=False)
    monkeypatch.delenv("XDG_CONFIG_HOME", raising=False)
    base = tmp_path / "custom" if xdg == "absolute" else tmp_path / ".config"
    if xdg is not None:
        monkeypatch.setenv("XDG_CONFIG_HOME", str(base) if xdg == "absolute" else xdg)
    preferred = base / "tonie-podcast-sync"
    legacy = tmp_path / ".toniepodcastsync"
    assert config.directory() == preferred
    preferred.mkdir(parents=True)
    legacy.mkdir()
    settings = '[creative_tonies.a]\npodcast="feed"'
    (legacy / "settings.toml").write_text(settings)
    (legacy / ".secrets.toml").write_text('[tonie_cloud_access]\nusername="old"\npassword="fake"')
    assert config.directory() == legacy
    assert "Legacy location" in CliRunner().invoke(app, ["doctor"]).output
    (preferred / "settings.toml").write_text("invalid = [")
    assert CliRunner().invoke(app, ["validate"]).exit_code == 2
    (preferred / "settings.toml").write_text(settings)
    assert config.directory() == preferred
    assert "tonie_cloud_access" not in config.load()
    monkeypatch.setenv("TPS_CONFIG_DIR", str(tmp_path / "explicit"))
    assert config.directory() == tmp_path / "explicit"


def test_container_mount_requires_explicit_override(tmp_path, monkeypatch):
    monkeypatch.setattr(Path, "home", lambda: tmp_path)
    monkeypatch.delenv("TPS_CONFIG_DIR", raising=False)
    monkeypatch.delenv("XDG_CONFIG_HOME", raising=False)
    exists = Path.exists
    monkeypatch.setattr(Path, "exists", lambda path: path == Path("/config/settings.toml") or exists(path))
    assert config.directory() == tmp_path / ".config" / "tonie-podcast-sync"
    monkeypatch.setenv("TPS_CONFIG_DIR", "/config")
    assert config.directory() == Path("/config")


@pytest.mark.parametrize(
    ("wipe", "mode"), [(None, SyncMode.REPLACE), (True, SyncMode.REPLACE), (False, SyncMode.APPEND)]
)
@pytest.mark.parametrize("maximum", [None, 300])
def test_legacy_config(wipe, mode, maximum):
    raw = {"podcast": "https://example.test", "maximum_length": 30}
    if wipe is not None:
        raw["wipe"] = wipe
    if maximum:
        raw["episode_max_duration_sec"] = maximum
    job = config.jobs({"creative_tonies": {"a": raw}})[0]
    assert job.mode == mode
    assert job.selection.max_duration == (maximum or 5400)


def test_cli_preview(tmp_path, monkeypatch):
    monkeypatch.setenv("TPS_CONFIG_DIR", str(tmp_path))
    monkeypatch.setenv("TONIE_USERNAME", "fake")
    monkeypatch.setenv("TONIE_PASSWORD", "test-secret")
    monkeypatch.setattr(
        "tonie_podcast_sync.cloud.TonieAPI.inventory", lambda *_: Inventory({"a": TonieSnapshot("a", "h", "name", ())})
    )
    (tmp_path / "settings.toml").write_text('[creative_tonies.a]\npodcast="tests/res/diemaus.xml"')
    runner = CliRunner()
    assert runner.invoke(app, ["validate"]).exit_code == 0
    for cmd in ("sync", "update-tonies"):
        result = runner.invoke(app, [cmd, "--dry-run", "--json"])
        assert result.exit_code == 0, result.output
        assert json.loads(result.output)["results"][0]["status"] == "planned"
        assert "test-secret" not in result.output
    assert runner.invoke(app, ["list-tonies"]).exit_code == 0
    result = runner.invoke(app, ["sync", "--dry-run", "--json", "--report-file", str(tmp_path)])
    assert result.exit_code == 1
    data = json.loads(result.stdout)
    assert data["local_errors"] == ["save_report"] and data["exit_code"] == 1
    assert data["results"][0]["status"] == "planned"


def test_no_settings_is_failure(tmp_path, monkeypatch):
    monkeypatch.setenv("TPS_CONFIG_DIR", str(tmp_path))
    assert CliRunner().invoke(app, ["sync"]).exit_code == 2


def test_credentials_and_filter_typo_before_login(tmp_path, monkeypatch):
    import os

    for key in list(os.environ):
        if key.startswith(("TONIE_", "TPS_")):
            monkeypatch.delenv(key)
    monkeypatch.setenv("TPS_CONFIG_DIR", str(tmp_path))
    runner = CliRunner()
    result = runner.invoke(app, ["list-tonies", "--json"])
    assert json.loads(result.output)["error"] == "MISSING_CREDENTIALS"
    for key in ("USERNAME", "PASSWORD"):
        name = "TPS_TONIE_CLOUD_ACCESS__" + key
        assert name in result.output
        monkeypatch.setenv(name, "fake")
    path = tmp_path / "settings.toml"
    path.write_text('[creative_tonies.a]\npodcast="example"\nincluded_title_string=["bed"]')
    assert "included_title_strings" in runner.invoke(app, ["sync", "--json"]).output
    path.write_text(path.read_text().replace("_string", "_strings"))
    assert runner.invoke(app, ["validate"]).exit_code == 0
