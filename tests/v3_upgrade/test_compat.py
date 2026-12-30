"""Temporary v3.4.2 upgrade suite. Remove tests/v3_upgrade as a unit.

The README examples are verbatim fenced blocks from c647014. Substitute only
the Tonie IDs; responses intercepts even the original public feed URLs.
"""

import json
import os
import re
from pathlib import Path

import pytest
import responses
from typer.testing import CliRunner

from tonie_podcast_sync import cloud
from tonie_podcast_sync.cli import app
from tonie_podcast_sync.toniepodcastsync import EpisodeSorting, Podcast, ToniePodcastSync

pytestmark = pytest.mark.acceptance
HERE = Path(__file__).parent
FEED = "https://example.com/podcast.xml"
DATE = "Mon, 01 Jan 2024 12:00:00 GMT"
INVENTORY = cloud.API + "/households/h/creativetonies"
STORAGE = "https://storage.invalid/upload"


def rss(*titles):
    items = "".join(
        f"<item><title>{title}</title><pubDate>{DATE}</pubDate><itunes:duration>1200</itunes:duration>"
        f'<enclosure url="https://audio.invalid/{i}.mp3" type="audio/mpeg"/></item>'
        for i, title in enumerate(titles)
    )
    return (
        '<rss version="2.0" xmlns:itunes="http://www.itunes.com/dtds/podcast-1.0.dtd">'
        f"<channel><title>Show</title>{items}</channel></rss>"
    )


@pytest.fixture
def legacy(tmp_path, monkeypatch):
    for key in list(os.environ):
        if key.startswith(("TPS_", "TONIE_", "XDG_")):
            monkeypatch.delenv(key)
    monkeypatch.setenv("HOME", str(tmp_path))
    monkeypatch.setenv("USERPROFILE", str(tmp_path))
    return tmp_path / ".toniepodcastsync"


@pytest.fixture
def http(monkeypatch, legacy):
    def prepare(session, url, path, volume, deadline):
        path.write_bytes(b"audio")
        return 1200

    monkeypatch.setattr("tonie_podcast_sync.sync.prepare", prepare)
    monkeypatch.setattr("tonie_podcast_sync.verification.time.sleep", lambda _: None)
    with responses.RequestsMock(assert_all_requests_are_fired=False) as mock:
        mock.post(cloud.SSO, json={"access_token": "fake"})
        mock.get(cloud.API + "/households", json=[{"id": "h", "name": "Home"}])
        mock.post(STORAGE)

        def file(request):
            number = sum(call.request.url == STORAGE for call in mock.calls)
            data = {"fileId": f"file-{number}", "request": {"url": STORAGE, "fields": {"key": "fake"}}}
            return 200, {}, json.dumps(data)

        mock.add_callback("POST", cloud.API + "/file", callback=file)
        yield mock


def inventory(http, *ids):
    targets = {
        key: {
            "id": key,
            "name": key.title(),
            "householdId": "h",
            "transcoding": False,
            "chapters": [],
            "chaptersPresent": 0,
            "secondsRemaining": 5400,
            "chaptersRemaining": 250,
        }
        for key in ids
    }

    def target(request):
        item = targets[request.url.rsplit("/", 1)[1]]
        if request.method == "PATCH":
            chapters = json.loads(request.body)["chapters"]
            item["chapters"] = [dict(c, id=c.get("id", f"ch-{i}"), seconds=1200) for i, c in enumerate(chapters)]
            item["chaptersPresent"] = len(chapters)
        return 200, {}, json.dumps(item)

    http.add_callback("GET", INVENTORY, callback=lambda _: (200, {}, json.dumps(list(targets.values()))))
    for key in ids:
        for method in ("GET", "PATCH"):
            http.add_callback(method, f"{INVENTORY}/{key}", callback=target)
    return targets


def invoke(command, answers=""):
    result = CliRunner().invoke(app, [command], input=answers)
    assert result.exit_code == 0, result.output
    return result.output


def install(legacy, settings):
    legacy.mkdir()
    (legacy / "settings.toml").write_text(settings)
    (legacy / ".secrets.toml").write_text('[tonie_cloud_access]\nusername = "user"\npassword = "fake"\n')


def test_readme_settings(http, legacy):
    install(legacy, (HERE / "readme.toml").read_text().replace("<tonie-id>", "green"))
    green = inventory(http, "green")["green"]
    http.get(FEED, body=rss("Vampir", "Other", "Brokkoli", "The Golden Goose"))
    invoke("update-tonies")
    assert [c["title"] for c in green["chapters"]] == [f"The Golden Goose ({DATE})", f"Other ({DATE})"]


def test_v3_wizard_settings_and_existing_chapter(http, legacy):
    # Fields written by v3.4.2 _save_settings_file, without optional README fields.
    install(
        legacy,
        f"""[creative_tonies.green]
podcast = "{FEED}"
name = "Green"
episode_sorting = "by_date_newest_first"
maximum_length = 90
episode_min_duration_sec = 0
volume_adjustment = 0
wipe = true
""",
    )
    green = inventory(http, "green")["green"]
    green.update(
        chapters=[{"id": "old", "file": "original", "title": f"Story ({DATE})", "seconds": 1200}],
        chaptersPresent=1,
        secondsRemaining=4200,
        chaptersRemaining=249,
    )
    http.get(FEED, body=rss("Story"))
    assert "Green" in invoke("list-tonies")
    invoke("update-tonies")
    assert any(c.request.url == FEED for c in http.calls)
    assert all(c.request.method == "GET" or c.request.url == cloud.SSO for c in http.calls)


@pytest.fixture
def env_credentials(legacy, monkeypatch):
    monkeypatch.setenv("TPS_TONIE_CLOUD_ACCESS__USERNAME", "user")
    monkeypatch.setenv("TPS_TONIE_CLOUD_ACCESS__PASSWORD", "fake")


def test_environment_only_on_fresh_install(http, env_credentials):
    inventory(http, "green")
    assert "Green" in invoke("list-tonies")


def test_legacy_commands_from_setup_to_sync(http, env_credentials):
    green = inventory(http, "green")["green"]
    http.get(FEED, body=rss("Story"))
    invoke("create-settings-file", f"y\n{FEED}\n\n\n\n\n\n\n")
    assert "Green" in invoke("list-tonies")
    assert not green["chapters"]
    invoke("update-tonies")
    assert [c["title"] for c in green["chapters"]] == [f"Story ({DATE})"]


def test_readme_python(http, capsys):
    targets = inventory(http, "green", "orange", "grey")
    http.get(re.compile(r"https://(?:feeds\.br|kinder\.wdr)\.de/"), body=rss("Story"))
    script = (HERE / "readme.py.txt").read_text()
    for key in targets:
        script = script.replace("<your-tonieID>", key, 1)
    exec(script, {})
    assert "Green" in capsys.readouterr().out
    for item in targets.values():
        assert [c["title"] for c in item["chapters"]] == [f"Story ({DATE})"]
    assert sum(c.request.url == STORAGE for c in http.calls) == 3


@pytest.mark.parametrize("fail", [False, True])
def test_scheduled_python_sync(http, fail):
    green = inventory(http, "green")["green"]
    http.get(FEED, body=rss("Trailer", "Story"))
    if fail:
        http.replace(responses.POST, STORAGE, status=400)
    podcast = Podcast(
        FEED, episode_sorting=EpisodeSorting.RANDOM, episode_min_duration_sec=900, excluded_title_strings=["trailer"]
    )
    assert podcast.feed.feed.title == "Show"
    assert [ep.title for ep in podcast.epList] == ["Story"]
    client = ToniePodcastSync("user", "fake")
    assert [t.id for t in client.get_tonies()] == ["green"]
    success = client.sync_podcast_to_tonie(podcast, "green", 38)
    assert success is not fail
    assert any(c.request.url == STORAGE for c in http.calls)
    assert [c["title"] for c in green["chapters"]] == ([] if fail else [f"Story ({DATE})"])
