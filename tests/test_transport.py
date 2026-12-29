import io

import pytest
import requests
import responses
from urllib3.filepost import encode_multipart_formdata

from tonie_podcast_sync.cloud import API, SSO, CloudError, TonieAPI, UploadBody, snapshot
from tonie_podcast_sync.domain import TonieSnapshot
from tonie_podcast_sync.feeds import parse_feed
from tonie_podcast_sync.media import MediaError, fetch
from tonie_podcast_sync.state import State

target = TonieSnapshot("id", "h", "name", ())
endpoint = API + "/households/h/creativetonies/id"


def test_mixed_inventory_with_stringified_metadata(api):
    client, mock = api
    data = {"episode": "a" * 64, "tps": "b" * 64}
    item = {
        "householdId": "h",
        "name": "A",
        "id": "a",
        "transcoding": False,
        "chaptersPresent": 1,
        "secondsRemaining": 5340,
        "chaptersRemaining": 249,
        "chapters": [{"id": "c", "title": "A", "file": "x", "seconds": 60, "additionalData": str(data)}],
    }
    mock.get(API + "/households", json=[{"name": "H", "id": "h"}])
    mock.get(API + "/households/h/creativetonies", json=[{"id": "bad"}, item])
    inventory = client.inventory()
    assert inventory.failures == {"bad": "INVALID_SNAPSHOT"}
    assert inventory["a"].chapters[0].data == data


@pytest.fixture
def api(monkeypatch):
    monkeypatch.setattr("time.sleep", lambda _: None)
    with responses.RequestsMock() as mock:
        mock.post(SSO, json={"access_token": "token"})
        client = TonieAPI("name", "password")
        yield client, mock
        client.close()


def test_reauth_only_rejected_request(api):
    client, mock = api
    mock.get(API + "/households", status=401)
    mock.get(API + "/households", json=[])
    assert client.inventory() == {}
    assert client.calls == 4


@pytest.mark.parametrize(("code", "calls"), [(401, 4), (403, 2), (429, 2), (503, 4)])
def test_bounded_retries(api, code, calls):
    client, mock = api
    mock.get(API + "/households", status=code, json={"retryInSeconds": 60})
    with pytest.raises(CloudError) as error:
        client.inventory()
    assert client.calls == calls
    if code == 429:
        assert error.value.retry_after == 60


def test_patch_timeout_never_replayed(api):
    client, mock = api
    mock.patch(endpoint, body=requests.Timeout())
    with pytest.raises(CloudError, match="UNCERTAIN"):
        client.commit(target, [{"file": "id", "title": "test"}])
    assert client.calls == 2


def test_upload_streams_without_bearer_and_reuses_ticket(api, tmp_path):
    client, mock = api
    storage = "https://store.example.test/upload"
    mock.post(API + "/file", json={"fileId": "id", "request": {"url": storage, "fields": {"key": "opaque"}}})
    mock.post(storage, status=503)
    mock.post(storage, status=204)
    audio = tmp_path / "test.mp3"
    audio.write_bytes(b"mp3 data")
    assert client.upload(audio) == "id"
    assert client.calls == 4
    assert "Authorization" not in mock.calls[-1].request.headers
    assert "multipart/form-data" in mock.calls[-1].request.headers["Content-Type"]


@responses.activate
def test_download_retries(monkeypatch):
    monkeypatch.setattr("time.sleep", lambda _: None)
    url = "https://example.test/audio"
    responses.get(url, body=requests.Timeout())
    responses.get(url, body=b"audio")
    buf = io.BytesIO()
    with requests.Session() as session:
        fetch(session, url, buf, 100, float("inf"))
        assert buf.getvalue() == b"audio"
        with pytest.raises(MediaError, match="TRANSFER_LIMIT"):
            fetch(session, url, buf, 2, float("inf"))


def test_streamed_form_matches_reference_encoding(tmp_path):
    audio = tmp_path / "test.mp3"
    audio.write_bytes(bytes(range(256)) * 5000)
    fields = {"key": "opaque", "policy": "value"}
    body = UploadBody(audio, fields)
    boundary = body.content_type.split("boundary=")[1]
    reference, _ = encode_multipart_formdata(
        {**fields, "file": (audio.name, audio.read_bytes(), "audio/mpeg")}, boundary
    )
    assert len(body) == len(reference)
    assert max(map(len, body)) <= 65536
    assert b"".join(body) == reference


@responses.activate
def test_feed_validators_and_corrupt_cache(tmp_path):
    url = "https://example.test/rss"
    rss = (
        b"<rss version='2.0'><channel><item><title>A</title><guid>https://example.test/a</guid></item></channel></rss>"
    )
    responses.get(url, body=rss, headers={"ETag": "v1"})
    responses.get(url, status=304)
    responses.get(url, body=rss)
    with requests.Session() as session:
        first = parse_feed(url, session, float("inf"), tmp_path)[0]
        assert parse_feed(url, session, float("inf"), tmp_path)[0] == first
        assert responses.calls[1].request.headers["If-None-Match"] == "v1"
        next(tmp_path.iterdir()).write_bytes(b"bad")
        assert parse_feed(url, session, float("inf"), tmp_path)[0] == first
        assert "If-None-Match" not in responses.calls[2].request.headers


def test_overlapping_sync_is_rejected(tmp_path):
    with State(tmp_path).lock(), pytest.raises(BlockingIOError), State(tmp_path).lock():
        pytest.fail("second sync acquired the lock")


@pytest.mark.parametrize("data", [{"tps": "a" * 64}, '{"tps":"' + "a" * 64 + '"}', str({"tps": "a" * 64}), "external"])
def test_cloud_preserves_serialized_chapter_metadata(data):
    raw = {
        "id": "id",
        "householdId": "h",
        "name": "a",
        "transcoding": False,
        "chaptersPresent": 1,
        "secondsRemaining": 5340,
        "chaptersRemaining": 249,
        "chapters": [{"id": "1", "file": "opaque", "seconds": 60, "title": "A", "additionalData": data}],
    }
    chapter = snapshot(raw).chapters[0]
    assert chapter.payload()["additionalData"] == data
    assert chapter.data == ({} if data == "external" else {"tps": "a" * 64})
