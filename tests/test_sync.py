import json
from dataclasses import replace

import pytest

from tonie_podcast_sync import Status, SyncJob, TonieSync, read_content, read_status
from tonie_podcast_sync.cloud import CloudError, Inventory
from tonie_podcast_sync.domain import Chapter, Episode, TonieSnapshot
from tonie_podcast_sync.feeds import FeedSnapshot
from tonie_podcast_sync.media import MediaError

job = SyncJob("a", "https://example.test/rss", 20)
feed = FeedSnapshot("feed", tuple(Episode(str(i), str(i), "today", -i, str(i), 600) for i in range(4)), "")
old = Chapter("old", "Old", 400, "opaque")


class Cloud:
    upload_count = 0
    calls = 0
    uncertain = False
    fail = None
    processing = False
    errors = ()

    def __init__(self):
        self.targets = {t: TonieSnapshot(t, "h", t, (old,)) for t in "ab"}
        self.uploads = []
        self.patches = []

    def inventory(self, ids):
        self.calls += 1
        return Inventory(self.targets)

    def read(self, target):
        return self.targets[target.id]

    def upload(self, path):
        self.uploads.append(path)
        if self.fail and len(self.uploads) == 2:
            raise self.fail
        self.upload_count += 1
        return f"file-{len(self.uploads)}"

    def commit(self, target, payload):
        assert payload
        self.patches.append(payload)
        chapters = tuple(
            Chapter(c.get("id", c["file"]), c["title"], 600, c["file"], c.get("additionalData", {})) for c in payload
        )
        new = replace(target, chapters=chapters, processing=self.processing, errors=self.errors)
        self.targets[target.id] = new
        if self.uncertain:
            raise CloudError("UNCERTAIN")
        return new

    def close(self):
        pass


@pytest.fixture
def client(monkeypatch, tmp_path):
    monkeypatch.setattr("tonie_podcast_sync.sync.TonieAPI", lambda *_: Cloud())
    monkeypatch.setattr("tonie_podcast_sync.sync.prepare", lambda *_: None)
    with TonieSync("user", "pwd", state_dir=tmp_path, verify_seconds=0) as c:
        yield c


def run(client, **options):
    return client.sync([job], feeds={job.feed_url: feed}, **options).results[0]


@pytest.mark.acceptance
def test_preview_then_one_commit_then_no_writes(client, monkeypatch):
    with monkeypatch.context() as preview:
        preview.setattr("tonie_podcast_sync.sync.prepare", lambda *_: pytest.fail("preview transferred audio"))
        assert run(client, dry_run=True).status == Status.PLANNED
    assert not client.cloud.patches
    assert not client.cloud.uploads
    result = run(client)
    assert result.status == Status.UPDATED
    assert [chapter.episode_title for chapter in result.content.chapters] == ["0", "1"]
    assert run(client).status == Status.UNCHANGED
    assert len(client.cloud.uploads) == 2
    assert len(client.cloud.patches) == 1


@pytest.mark.acceptance
def test_upload_failure_never_commits_partial_replacement(client, tmp_path):
    before = client.inspect_content(["a"])["a"]
    assert before.chapters[0].title == old.title
    client.cloud.fail = CloudError("UPLOAD_FAILED")
    result = run(client)
    assert result.status == Status.FAILED
    assert result.content is None
    assert result.error.operation == "upload_audio"
    assert result.uploads == 1 and result.planned_seconds == 1200
    assert not client.cloud.patches
    assert client.cloud.targets["a"].chapters == (old,)
    assert read_content(tmp_path, ["a"])["a"] == before


def test_missing_download_gets_a_replacement_within_budget(client, monkeypatch):
    def prepare(_, url, *_args):
        if url == "0":
            raise MediaError("DOWNLOAD_FAILED")
        return 600

    monkeypatch.setattr("tonie_podcast_sync.sync.prepare", prepare)
    result = run(client)
    assert result.status == Status.DEGRADED
    assert [ep.guid for ep in result.plan.downloads] == ["1", "2"]


def test_no_replacement_no_write(client, monkeypatch):
    def fail(*_args):
        raise MediaError("DOWNLOAD_FAILED")

    monkeypatch.setattr("tonie_podcast_sync.sync.prepare", fail)
    assert run(client).status == Status.FAILED
    assert not client.cloud.patches


def test_replan_measured_duration(client, monkeypatch):
    monkeypatch.setattr("tonie_podcast_sync.sync.prepare", lambda *_: 620)
    assert len(run(client).plan.entries) == 1


def test_lost_response_reconciles_without_second_patch(client):
    client.cloud.uncertain = True
    result = run(client)
    assert result.status == Status.UPDATED and result.error is None
    assert len(client.cloud.patches) == 1


def test_recover_after_processing_with_rc6_journal(client, tmp_path):
    client.cloud.processing = True
    assert run(client).status == Status.PENDING
    path = tmp_path / "sync.json"
    journal = json.loads(path.read_bytes())
    journal["records"]["a"]["token"] = "legacy"
    path.write_text(json.dumps(journal))
    client.cloud.targets["a"] = replace(client.cloud.targets["a"], processing=False)
    assert run(client).reason == "RECOVERED"
    assert run(client).status == Status.UNCHANGED
    assert len(client.cloud.patches) == 1


def test_transcoding_error_not_success(client):
    client.cloud.errors = ("tooLong",)
    result = run(client)
    assert result.reason == "TRANSCODING_FAILED"
    assert result.error.operation == "verify_chapters"
    assert result.error.service_code == "tooLong"


@pytest.mark.acceptance
def test_rate_limit_stops_other_jobs_and_survives_restart(client, tmp_path):
    client.cloud.fail = CloudError("RATE_LIMITED", 60)
    report = client.sync([job, replace(job, tonie_id="b")], feeds={job.feed_url: feed})
    assert report.exit_code == 1
    assert all(r.reason == "RATE_LIMITED" for r in report.results)
    status = read_status(tmp_path)
    assert status["cooldown"] and "cooldown" not in status["targets"]
    assert client.sync([job]).cloud_requests == 0


def test_unsaved_cooldown_still_stops_requests_in_same_client(client, monkeypatch):
    def fail(*_):
        raise OSError

    monkeypatch.setattr("tonie_podcast_sync.state.atomic_write", fail)
    client.cloud.fail = CloudError("RATE_LIMITED", 60)
    result = run(client)
    assert result.reason == "RATE_LIMITED" and result.local_errors == ("save_cooldown",)
    assert client.sync([job]).cloud_requests == 0


def test_isolation_and_feed_reuse(client, monkeypatch):
    def parse(*_):
        raise MediaError("BAD_FEED")

    monkeypatch.setattr("tonie_podcast_sync.sync.parse_feed", parse)
    report = client.sync([replace(job, feed_url="bad"), replace(job, tonie_id="b")], feeds={job.feed_url: feed})
    assert [r.status for r in report.results] == [Status.FAILED, Status.UPDATED]
    assert report.results[0].error.operation == "fetch_feed"
    assert report.exit_code == 1


def test_concurrent_edit_aborts(client, monkeypatch):
    monkeypatch.setattr(client.cloud, "read", lambda t: replace(t, chapters=()))
    assert run(client).reason == "CONCURRENT_EDIT"
    assert not client.cloud.patches


def test_combined_playlist_one_write_then_reuse_and_no_append_duplicate(client):
    from tonie_podcast_sync import PodcastSource, SelectionPolicy, SyncMode

    sources = (
        PodcastSource("x", 10, SelectionPolicy(included_titles=("0", "1"), excluded_titles=("0",))),
        PodcastSource("y", 10),
    )
    combined = SyncJob("a", sources=sources)
    feeds = dict.fromkeys(("x", "y"), feed)
    first = client.sync([combined], feeds=feeds)
    assert [c.episode_title for c in first.content["a"].chapters] == ["1", "0"]
    assert first.uploads == 2
    assert client.sync([combined], feeds=feeds).results[0].status == Status.UNCHANGED
    assert client.inspect_content(["a"], offline=True)["a"].chapters == first.content["a"].chapters
    small = replace(feed, episodes=feed.episodes[:1])
    assert client.sync([SyncJob("a", "y", mode=SyncMode.APPEND, volume_db=2)], feeds={"y": small}).uploads == 0
    assert len(client.cloud.patches) == 1


def test_skip_oversized_replacement(client, monkeypatch):
    def download(_, url, *args):
        if url == "0":
            raise MediaError("DOWNLOAD_FAILED")

    monkeypatch.setattr("tonie_podcast_sync.sync.prepare", download)
    pool = replace(feed, episodes=tuple(replace(e, seconds=1200 if e.guid == "2" else 600) for e in feed.episodes))
    result = client.sync([job], feeds={job.feed_url: pool})
    assert [c.episode_title for c in result.content["a"].chapters] == ["1", "3"]


@pytest.mark.acceptance
def test_manual_edit_after_pending_requires_explicit_acceptance(client):
    previous = client.inspect_content(["a"])["a"]
    client.cloud.processing = True
    assert run(client).status == Status.PENDING
    client.cloud.targets["a"] = replace(client.cloud.targets["a"], processing=False, chapters=())
    assert set(client.inspect_content(["a", "b"])) == {"b"}
    assert client.inspect_content(["a"], offline=True)["a"] == previous
    assert client.recover("a").reason == "CHECK_JOURNAL"
    assert client.inspect_content(["a"], offline=True)["a"] == previous
    assert client.recover("a", accept_current=True).reason == "ACCEPTED"
    assert client.inspect_content(["a"], offline=True)["a"].chapters == ()
    assert client.inspect_content(["a"])["a"].chapters == ()
    assert len(client.cloud.patches) == 1


@pytest.mark.acceptance
@pytest.mark.parametrize("fail_write", [False, True])
def test_explicit_recovery_updates_offline_state(client, tmp_path, monkeypatch, fail_write):
    previous = client.inspect_content(["a"])["a"]
    client.cloud.processing = True
    assert run(client).status == Status.PENDING
    pending = read_status(tmp_path)["targets"]["a"]
    assert pending["pending"] and pending["at"]
    assert client.recover("a").status == Status.PENDING
    assert read_content(tmp_path, ["a"])["a"] == previous
    client.cloud.targets["a"] = replace(client.cloud.targets["a"], processing=False)
    calls = client.cloud.calls
    if fail_write:

        def fail(*_):
            raise OSError

        monkeypatch.setattr("tonie_podcast_sync.content.atomic_write", fail)
    recovered = client.recover("a")
    assert recovered.ok and recovered.reason == "RECOVERED"
    assert [c.title for c in recovered.content.chapters] == ["0 (today)", "1 (today)"]
    assert client.cloud.calls == calls + 1 and len(client.cloud.patches) == 1
    assert recovered.local_errors == (("save_content",) if fail_write else ())
    confirmed = read_status(tmp_path)["targets"]["a"]
    assert not confirmed["pending"] and confirmed["at"]
    expected = previous if fail_write else recovered.content
    assert read_content(tmp_path, ["a"])["a"] == expected
    assert client.recover("a").reason == "NO_PENDING_WRITE"
    assert read_content(tmp_path, ["a"])["a"] == expected


@pytest.mark.acceptance
@pytest.mark.parametrize("operation", ["fetch_feed", "download_audio"])
def test_local_deadline_allows_other_updates_and_verification(client, monkeypatch, operation):
    from tonie_podcast_sync import ErrorInfo

    client.cloud.targets["c"] = replace(client.cloud.targets["a"], id="c")
    jobs = [job, replace(job, tonie_id="b", feed_url="slow"), replace(job, tonie_id="c")]

    def timeout(*_):
        raise MediaError("DEADLINE", ErrorInfo(operation))

    def prepare(_, url, *_args):
        if url == "slow":
            timeout()
        return 600

    monkeypatch.setattr("tonie_podcast_sync.sync.parse_feed", timeout)
    monkeypatch.setattr("tonie_podcast_sync.sync.prepare", prepare)
    feeds = {job.feed_url: feed}
    if operation == "download_audio":
        feeds["slow"] = replace(feed, episodes=(replace(feed.episodes[0], url="slow"),))
    report = client.sync(jobs, feeds=feeds)
    assert [r.status for r in report.results] == [Status.UPDATED, Status.FAILED, Status.UPDATED]
    assert report.results[1].reason == "DEADLINE" and report.results[1].error.operation == operation
    assert set(report.content) == {"a", "c"}
    assert len(client.cloud.patches) == 2 and report.exit_code == 1


@pytest.mark.acceptance
@pytest.mark.parametrize("failure", ["save_content", "save_state"])
def test_local_write_failure_preserves_verified_batch(client, monkeypatch, tmp_path, failure):
    from tonie_podcast_sync import state

    previous = client.inspect_content(["a"])["a"]
    write = state.atomic_write
    failed = False

    def write_once(path, data):
        nonlocal failed
        if not failed and (failure == "save_content" or b"confirmed_at" in data):
            failed = True
            raise OSError("private path")
        write(path, data)

    module = "content" if failure == "save_content" else "state"
    monkeypatch.setattr(f"tonie_podcast_sync.{module}.atomic_write", write_once)
    report = client.sync([job, replace(job, tonie_id="b")], feeds={job.feed_url: feed})
    assert report.exit_code == 1 and report.as_dict()["verified"] == 2
    assert set(report.content) == {"a", "b"}
    assert all(r.status == Status.UPDATED and r.ok for r in report.results)
    affected = next(r for r in report.results if r.local_errors)
    assert affected.as_dict()["local_errors"] == [failure]
    assert sum(bool(r.local_errors) for r in report.results) == 1
    assert "private path" not in json.dumps(report.as_dict())
    if failure == "save_content":
        assert read_content(tmp_path, ["a"])["a"] == previous
    else:
        recovered = client.recover(affected.tonie_id)
        assert recovered.reason == "RECOVERED"
        assert recovered.content.chapters == affected.content.chapters
    assert len(client.cloud.patches) == 2


@pytest.mark.acceptance
def test_transcoding_preserves_substitution_until_recovery(client, monkeypatch):
    def prepare(_, url, *_args):
        if url == "0":
            raise MediaError("DOWNLOAD_FAILED")
        return 600

    monkeypatch.setattr("tonie_podcast_sync.sync.prepare", prepare)
    client.cloud.processing = True
    for result in (run(client), client.recover("a")):
        assert result.status == Status.PENDING and result.reason == "TRANSCODING"
        assert result.as_dict()["fallback"]
    client.cloud.targets["a"] = replace(client.cloud.targets["a"], processing=False)
    recovered = run(client)
    assert recovered.status == Status.DEGRADED and recovered.reason == "RECOVERED" and recovered.fallback
    assert len(client.cloud.patches) == 1


@pytest.mark.acceptance
def test_repeated_random_sync_changes_first_title_even_with_overlong_pin(client):
    from tonie_podcast_sync import EpisodeSorting, SelectionPolicy

    policy = SelectionPolicy(EpisodeSorting.RANDOM, pinned_titles=("long",))
    pool = replace(feed, episodes=(replace(feed.episodes[2], title="long", seconds=5500), *feed.episodes[:2]))
    configured = replace(job, selection=policy, max_minutes=10)
    previous = None
    for _ in range(4):
        report = client.sync([configured], feeds={job.feed_url: pool})
        current = report.content["a"].chapters[0].episode_title
        assert current in {"0", "1"} and current != previous
        previous = current


@pytest.mark.acceptance
def test_restart_after_commit_reconciles_without_resubmitting(client, monkeypatch, tmp_path):
    backend = client.cloud
    commit = backend.commit

    def interrupt(*args):
        commit(*args)
        raise SystemExit

    monkeypatch.setattr(backend, "commit", interrupt)
    with pytest.raises(SystemExit):
        run(client)
    monkeypatch.setattr("tonie_podcast_sync.sync.TonieAPI", lambda *_: backend)
    monkeypatch.setattr("tonie_podcast_sync.sync.parse_feed", lambda *_: pytest.fail("unexpected feed access"))
    with TonieSync("user", "pwd", state_dir=tmp_path) as fresh:
        recovered = fresh.sync([job])
        assert recovered.results[0].reason == "RECOVERED"
        assert [c.title for c in recovered.content["a"].chapters] == [e.label for e in feed.episodes[:2]]
        assert run(fresh).status == Status.UNCHANGED
    assert len(backend.uploads) == 2
    assert len(backend.patches) == 1


@pytest.mark.acceptance
def test_repeated_sync_checks_shared_feed_once_and_uploads_only_new_episode(client, monkeypatch):
    reads = []
    current = feed

    def parse(url, *_):
        reads.append(url)
        return current, None

    monkeypatch.setattr("tonie_podcast_sync.sync.parse_feed", parse)
    jobs = [job, replace(job, tonie_id="b")]
    assert client.sync(jobs).uploads == 4
    repeat = client.sync(jobs)
    assert repeat.cloud_requests == 1 and repeat.uploads == 0
    assert all(r.status == Status.UNCHANGED for r in repeat.results)
    latest = Episode("new", "New", "today", 1, "new", 600)
    current = replace(feed, episodes=(latest, *feed.episodes))
    updated = client.sync(jobs)
    assert updated.uploads == 2
    for key in ("a", "b"):
        assert [c.episode_title for c in updated.content[key].chapters] == ["New", "0"]
    assert reads == [job.feed_url] * 3
    assert len(client.cloud.patches) == 4
