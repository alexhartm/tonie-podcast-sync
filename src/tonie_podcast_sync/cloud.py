"""Small REST v2 client. Cloud, SSO and media storage have separate trust boundaries."""

from __future__ import annotations

import json
import math
import re
import time
from pathlib import Path
from urllib.parse import quote

import requests
from urllib3.filepost import choose_boundary, encode_multipart_formdata

from .diagnostics import ErrorInfo, network_error, validation_error
from .domain import Chapter, TonieSnapshot

API = "https://api.tonie.cloud/v2"
SSO = "https://login.tonies.com/auth/realms/tonies/protocol/openid-connect/token"


class CloudError(Exception):
    def __init__(self, code: str, retry_after: int = 0, *, info: ErrorInfo | None = None):
        super().__init__(code)
        self.code = code
        self.retry_after = retry_after
        self.info = info


class Inventory(dict[str, TonieSnapshot]):
    def __init__(self, targets: dict[str, TonieSnapshot] | None = None):
        super().__init__(targets or {})
        self.failures: dict[str, str] = {}
        self.unavailable_households = 0
        self.household_error: ErrorInfo | None = None


def chapter_data(value: object) -> dict:
    """Cloud v2 also returns stringified objects. Never evaluate arbitrary input."""
    if isinstance(value, dict):
        return value
    if isinstance(value, str):
        try:
            decoded = json.loads(value)
        except ValueError:
            # Some deployments stringify the submitted object with single quotes.
            pair = r"'(?:tps|episode)':\s*'[a-f0-9]{64}'"
            if re.fullmatch(rf"\{{\s*{pair}(?:,\s*{pair})?\s*\}}", value):
                return json.loads(value.replace("'", '"'))
            return {}
        if isinstance(decoded, dict):
            return decoded
    return {}


def snapshot(raw: dict, household_name: str = "") -> TonieSnapshot:
    chapters = tuple(
        Chapter(
            c["id"],
            c["title"],
            float(c.get("seconds") or 0),
            c["file"],
            chapter_data(c.get("additionalData")),
            c.get("type") or "file",
            c.get("additionalData"),
        )
        for c in raw["chapters"]
    )
    processing = raw["transcoding"] or any(c.get("transcoding") for c in raw["chapters"])
    if (
        len(chapters) != raw["chaptersPresent"]
        or not isinstance(raw["transcoding"], bool)
        or len({c.id for c in chapters}) != len(chapters)
        or any(not c.id or not c.file for c in chapters)
        or (not processing and any(not math.isfinite(c.seconds) or c.seconds <= 0 for c in chapters))
    ):
        raise CloudError("INVALID_SNAPSHOT")
    return TonieSnapshot(
        raw["id"],
        raw["householdId"],
        raw["name"],
        chapters,
        processing,
        tuple(e["reason"] for e in raw.get("transcodingErrors") or ()),
        float(raw["secondsRemaining"]),
        int(raw["chaptersRemaining"]),
        raw.get("lastUpdate"),
        raw.get("imageUrl", ""),
        household_name,
    )


def endpoint(target: TonieSnapshot) -> str:
    return f"/households/{quote(target.household, safe='')}/creativetonies/{quote(target.id, safe='')}"


class UploadBody:
    """Encode the signed form with urllib3, streaming only the last (audio) part."""

    def __init__(self, path: Path, fields: dict):
        self.path = path
        boundary = choose_boundary()
        form = {**fields, "file": (path.name, b"", "audio/mpeg")}
        empty, self.content_type = encode_multipart_formdata(form, boundary=boundary)
        self.trailer = f"\r\n--{boundary}--\r\n".encode()
        if not empty.endswith(self.trailer):
            raise CloudError("INVALID_MULTIPART")
        self.header = empty[: -len(self.trailer)]

    def __len__(self):
        return len(self.header) + self.path.stat().st_size + len(self.trailer)

    def __iter__(self):
        yield self.header
        with self.path.open("rb") as audio:
            while chunk := audio.read(65536):
                yield chunk
        yield self.trailer


class TonieAPI:
    def __init__(self, username: str, password: str):
        if not username or not password:
            raise CloudError("MISSING_CREDENTIALS")
        self._credentials = {
            "username": username,
            "password": password,
            "client_id": "my-tonies",
            "grant_type": "password",
            "scope": "openid",
        }
        self._token = ""
        self._session = requests.Session()
        self._storage = requests.Session()
        self.calls = 0
        self.upload_count = 0
        self._groups: list[dict] = []
        self.deadline = float("inf")

    def close(self):
        self._session.close()
        self._storage.close()

    def _login(self):
        for attempt in range(2):
            try:
                self.calls += 1
                response = self._session.post(SSO, data=self._credentials, timeout=(8, 25), allow_redirects=False)
                if response.status_code != 200:
                    raise CloudError("LOGIN_FAILED", info=ErrorInfo("authenticate", response.status_code))
                data = response.json()
                token = data.get("access_token") if isinstance(data, dict) else None
                if not isinstance(token, str) or not token:
                    raise CloudError("LOGIN_FAILED", info=ErrorInfo("authenticate", 200))
                self._token = token
                return
            except ValueError:
                raise CloudError("LOGIN_FAILED", info=ErrorInfo("authenticate")) from None
            except requests.RequestException as exc:
                if attempt:
                    raise CloudError("LOGIN_UNAVAILABLE", info=network_error("authenticate", exc)) from None
                time.sleep(2)

    def _request(self, operation: str, method: str, path: str, body: dict | None = None):
        refreshed = False
        retries = 0
        while True:
            if time.monotonic() >= self.deadline:
                raise CloudError("DEADLINE", info=ErrorInfo(operation))
            if not self._token:
                self._login()
            self.calls += 1
            try:
                response = self._session.request(
                    method,
                    API + path,
                    json=body,
                    timeout=(8, 25),
                    headers={"Authorization": f"Bearer {self._token}"},
                    allow_redirects=False,
                )
                status = response.status_code
                failure = ErrorInfo(operation, status)
            except requests.RequestException as exc:
                status = 0
                failure = network_error(operation, exc)
            if status == 401 and not refreshed:
                self._token = ""
                refreshed = True
                continue
            if status == 429:
                try:
                    delay = int(response.json()["retryInSeconds"])
                except (KeyError, TypeError, ValueError):
                    header = response.headers.get("Retry-After", "")
                    delay = int(header) if header.isdecimal() else 300
                raise CloudError("RATE_LIMITED", max(1, delay), info=ErrorInfo(operation, status))
            if status == 0 or status >= 500 or status == 408:
                if method == "GET" and retries < 2:
                    time.sleep(2**retries)
                    retries += 1
                    continue
                raise CloudError("UNCERTAIN" if method == "PATCH" else "CLOUD_UNAVAILABLE", info=failure)
            if not 200 <= status < 300:
                raise CloudError(f"HTTP_{status}", info=validation_error(operation, response))
            try:
                return response.json()
            except ValueError:
                code = "UNCERTAIN" if method == "PATCH" else "INVALID_RESPONSE"
                raise CloudError(code, info=ErrorInfo(operation, status, detail="Invalid JSON response.")) from None

    def inventory(self, wanted: set[str] | None = None) -> Inventory:
        result = Inventory()
        if not self._groups:
            groups = self._request("list_households", "GET", "/households")
            if not isinstance(groups, list):
                raise CloudError("INVALID_RESPONSE", info=ErrorInfo("list_households"))
            self._groups = groups
        for group in self._groups:
            if not isinstance(group, dict) or not isinstance(group.get("id"), str):
                result.unavailable_households += 1
                continue
            path = f"/households/{quote(group['id'], safe='')}/creativetonies"
            try:
                items = self._request("list_tonies", "GET", path)
            except CloudError as exc:
                if exc.code not in {"HTTP_403", "HTTP_404", "CLOUD_UNAVAILABLE", "INVALID_RESPONSE"}:
                    raise
                result.unavailable_households += 1
                result.household_error = exc.info
                continue
            if not isinstance(items, list):
                result.unavailable_households += 1
                continue
            for item in items:
                if not isinstance(item, dict) or not isinstance(item.get("id"), str):
                    result.unavailable_households += 1
                    continue
                if wanted is None or item["id"] in wanted:
                    try:
                        if item["householdId"] != group["id"]:
                            raise CloudError("INVALID_SNAPSHOT")
                        result[item["id"]] = snapshot(item, group["name"])
                    except (CloudError, KeyError, ValueError, TypeError, AttributeError, OverflowError):
                        result.failures[item["id"]] = "INVALID_SNAPSHOT"
            if wanted and wanted <= result.keys():
                break
        return result

    def read(self, target: TonieSnapshot) -> TonieSnapshot:
        return snapshot(self._request("check_target", "GET", endpoint(target)), target.household_name)

    def commit(self, target: TonieSnapshot, chapters: list[dict]) -> TonieSnapshot:
        if not 1 <= len(chapters) <= 250:
            raise ValueError("Invalid playlist")
        raw = self._request("update_chapters", "PATCH", endpoint(target), {"chapters": chapters})
        try:
            return snapshot(raw, target.household_name)
        except (KeyError, ValueError, TypeError, CloudError, AttributeError):
            raise CloudError(
                "UNCERTAIN", info=ErrorInfo("update_chapters", detail="Invalid chapter response.")
            ) from None

    def upload(self, path: Path) -> str:
        ticket = self._request("request_upload", "POST", "/file", {})
        form = ticket.get("request") if isinstance(ticket, dict) else None
        if not isinstance(form, dict) or not isinstance(form.get("fields"), dict) or not ticket.get("fileId"):
            raise CloudError("INVALID_RESPONSE", info=ErrorInfo("request_upload"))
        if not isinstance(form.get("url"), str) or not form["url"].startswith("https://"):
            raise CloudError("INVALID_UPLOAD_URL", info=ErrorInfo("request_upload"))
        failure = ErrorInfo("upload_audio")
        for attempt in range(3):
            if time.monotonic() >= self.deadline:
                raise CloudError("DEADLINE")
            encoder = UploadBody(path, form["fields"])
            try:
                self.calls += 1
                response = self._storage.post(
                    form["url"],
                    data=encoder,
                    timeout=(10, 180),
                    headers={"Content-Type": encoder.content_type},
                    allow_redirects=False,
                )
                if 200 <= response.status_code < 300:
                    self.upload_count += 1
                    return ticket["fileId"]
                failure = ErrorInfo("upload_audio", response.status_code)
                if response.status_code < 500:
                    break
            except requests.RequestException as exc:
                failure = network_error("upload_audio", exc)
            if attempt < 2:
                time.sleep(2**attempt)
        raise CloudError("UPLOAD_FAILED", info=failure)
