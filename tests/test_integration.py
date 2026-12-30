"""Exercise the CLI against a local RSS, storage and Cloud server."""

import json
import os
import shutil
import subprocess
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from threading import Thread

import pytest
import requests
import responses
from typer.testing import CliRunner

from tonie_podcast_sync import cli, cloud
from tonie_podcast_sync.cli import app


@pytest.mark.acceptance
@pytest.mark.parametrize(
    ("failure", "operation", "code", "uploads"),
    [
        ("ticket", "request_upload", None, 0),
        ("storage", "upload_audio", None, 0),
        ("validation", "update_chapters", "chapterTitleTooLong", 1),
        ("unknown", "update_chapters", None, 1),
        ("timeout", "update_chapters", None, 1),
    ],
)
def test_cli_failure_diagnostics(tmp_path, monkeypatch, failure, operation, code, uploads):
    marker = "PRIVATE_RESPONSE_DATA"
    monkeypatch.setenv("TPS_CONFIG_DIR", str(tmp_path))
    for field in ("USERNAME", "PASSWORD"):
        monkeypatch.setenv("TPS_TONIE_CLOUD_ACCESS__" + field, marker)
    feed = "https://example.test/rss"
    audio = "https://example.test/audio"
    (tmp_path / "settings.toml").write_text(f'[creative_tonies.a]\npodcast="{feed}"')

    def prepare(_, url, path, *_args):
        path.write_bytes(b"audio")
        return 3

    monkeypatch.setattr("tonie_podcast_sync.sync.prepare", prepare)
    target = {
        "id": "a",
        "householdId": "h",
        "name": "A",
        "transcoding": False,
        "chapters": [],
        "chaptersPresent": 0,
        "secondsRemaining": 5400,
        "chaptersRemaining": 250,
    }
    inventory = cloud.API + "/households/h/creativetonies"
    storage = "https://storage.example.test/upload"
    ticket = {"fileId": marker, "request": {"url": storage, "fields": {"key": marker}}}
    error = {"errors": [{"code": marker, "message": marker, "errorCode": [marker]}]}
    if failure == "validation":
        error = {"errors": [{"code": "invalidChapters", "errorCode": code, "message": marker}]}
    with responses.RequestsMock() as mock:
        mock.post(cloud.SSO, json={"access_token": marker})
        mock.get(cloud.API + "/households", json=[{"id": "h", "name": "H"}])
        mock.get(inventory, json=[target])
        mock.get(feed, body=f'<rss><channel><item><title>Test</title><enclosure url="{audio}"/></item></channel></rss>')
        if failure == "ticket":
            mock.post(cloud.API + "/file", status=400, json=error)
        else:
            mock.post(cloud.API + "/file", json=ticket)
            mock.post(storage, status=400 if failure == "storage" else 200, body=marker)
        if uploads:
            mock.get(inventory + "/a", json=target)
            if failure == "timeout":
                mock.patch(inventory + "/a", body=requests.Timeout(marker))

                def client(settings, state_dir):
                    return cli.TonieSync("user", marker, state_dir=tmp_path / "state", verify_seconds=0)

                monkeypatch.setattr(cli, "configured_client", client)
            else:
                mock.patch(inventory + "/a", status=400, json=error)
        path = tmp_path / "report.json"
        result = CliRunner().invoke(app, ["sync", "--verbose", "--report-file", str(path)])
        assert result.exit_code == 1
        assert operation.replace("_", " ").capitalize() in result.output and "Planned:" in result.output
        assert marker not in result.output + path.read_text()
        item = json.loads(path.read_bytes())["results"][0]
        assert item["observed"]["chapters"] == []
        assert item["desired"][0]["seconds"] == item["planned_seconds"] == 3
        assert item["uploads"] == uploads
        assert item["error"]["operation"] == operation
        assert item["error"]["service_code"] == code
        assert sum(c.request.method == "PATCH" for c in mock.calls) == uploads
        if failure == "timeout":
            assert item["status"] == "unknown"
            assert item["error"]["detail"] == "Request timed out."
            assert json.loads((tmp_path / "state/sync.json").read_bytes())["records"]["a"]["pending"]
        else:
            assert item["status"] == "failed"
            assert item["error"]["http_status"] == 400
            if code:
                assert "128 characters" in item["error"]["detail"]


def audio_available():
    if not all(shutil.which(x) for x in ("ffmpeg", "ffprobe")):
        return False
    encoders = subprocess.run(["ffmpeg", "-hide_banner", "-encoders"], capture_output=True, check=False)
    probe = subprocess.run(["ffprobe", "-version"], capture_output=True, check=False)
    return b"libmp3lame" in encoders.stdout and probe.returncode == 0


def test_cli_sync_over_http(tmp_path, monkeypatch):
    if not audio_available():
        if os.getenv("TPS_REQUIRE_AUDIO") == "1":
            pytest.fail("Install FFmpeg with libmp3lame and ffprobe")
        pytest.skip("No MP3 encoder or ffprobe")
    source = tmp_path / "tone.mp3"
    subprocess.run(["ffmpeg", "-v", "error", "-f", "lavfi", "-i", "sine=duration=1", str(source)], check=True)
    target = {
        "id": "a",
        "name": "A",
        "householdId": "h",
        "transcoding": False,
        "chapters": [],
        "chaptersPresent": 0,
        "secondsRemaining": 5400,
        "chaptersRemaining": 250,
    }
    uploads = []
    patches = []

    class Handler(BaseHTTPRequestHandler):
        def log_message(self, *_):
            pass

        def send(self, data):
            self.send_response(200)
            self.end_headers()
            self.wfile.write(data if isinstance(data, bytes) else json.dumps(data).encode())

        def do_GET(self):
            if self.path == "/rss":
                self.send(
                    f"""<rss version="2.0"><channel><title>Show</title><item><title>Tone</title>
                    <enclosure url="{url}/audio" type="audio/mpeg"/></item></channel></rss>""".encode()
                )
            elif self.path == "/audio":
                self.send(source.read_bytes())
            elif self.path == "/households":
                self.send([{"id": "h", "name": "H"}])
            elif self.path.endswith("/creativetonies"):
                self.send([target])
            elif self.path.endswith("/a"):
                self.send(target)
            else:
                self.send_error(404)

        def do_POST(self):
            body = self.rfile.read(int(self.headers["Content-Length"]))
            if self.path == "/login":
                self.send({"access_token": "fake"})
            elif self.path == "/file":
                self.send(
                    {"fileId": "file", "request": {"url": "https://storage.invalid/upload", "fields": {"key": "x"}}}
                )
            elif self.path == "/upload":
                uploads.append((self.headers.get("Authorization"), body))
                self.send({})
            else:
                self.send_error(404)

        def do_PATCH(self):
            chapters = json.loads(self.rfile.read(int(self.headers["Content-Length"])))["chapters"]
            patches.append(chapters)
            target.update(chapters=[dict(c, id="chapter", seconds=2) for c in chapters], chaptersPresent=len(chapters))
            self.send(target)

    with ThreadingHTTPServer(("127.0.0.1", 0), Handler) as server:
        url = f"http://127.0.0.1:{server.server_port}"
        monkeypatch.setattr(cloud, "API", url)
        monkeypatch.setattr(cloud, "SSO", url + "/login")
        original = cloud.requests.Session.post

        def local_post(session, endpoint, **kwargs):
            if endpoint == "https://storage.invalid/upload":
                endpoint = url + "/upload"
            return original(session, endpoint, **kwargs)

        monkeypatch.setattr(cloud.requests.Session, "post", local_post)
        monkeypatch.setattr("tonie_podcast_sync.verification.time.sleep", lambda _: None)
        monkeypatch.setenv("TPS_CONFIG_DIR", str(tmp_path))
        for field in ("USERNAME", "PASSWORD"):
            monkeypatch.setenv("TPS_TONIE_CLOUD_ACCESS__" + field, "fake")
        (tmp_path / "settings.toml").write_text(f'[creative_tonies.a]\npodcast="{url}/rss"\nvolume_adjustment=-3')
        Thread(target=server.serve_forever, daemon=True).start()
        try:
            runner = CliRunner()
            report = tmp_path / "report.json"
            result = runner.invoke(app, ["sync", "--json", "--report-file", str(report)])
            assert result.exit_code == 0, result.output
            assert json.loads(result.output) == json.loads(report.read_bytes())
            assert json.loads(result.output)["verified"] == 1
            assert len(uploads) == len(patches) == 1
            auth, body = uploads[0]
            assert auth is None and b"audio/mpeg" in body and source.read_bytes() not in body
            assert patches[0][0]["file"] == "file"
            assert "Confirmed" in runner.invoke(app, ["status"]).output
            assert json.loads(runner.invoke(app, ["doctor", "--json"]).output)["state_writable"]
        finally:
            server.shutdown()
