"""Resource-bounded transfers and optional audio processing."""

from __future__ import annotations

import math
import shutil
import subprocess
import time
from pathlib import Path
from typing import BinaryIO

import requests

from .diagnostics import ErrorInfo, network_error


class MediaError(Exception):
    def __init__(self, code: str, info: ErrorInfo | None = None):
        super().__init__(code)
        self.info = info


def fetch(
    session: requests.Session,
    url: str,
    output: BinaryIO,
    limit: int,
    deadline: float,
    headers: dict | None = None,
    *,
    feed: bool = False,
) -> requests.Response:
    operation = "fetch_feed" if feed else "download_audio"
    for attempt in range(3):
        if time.monotonic() >= deadline:
            raise MediaError("DEADLINE", ErrorInfo(operation))
        try:
            with session.get(url, timeout=(10, 45), stream=True, headers=headers) as response:
                if headers and response.status_code == 304:
                    return response
                if 400 <= response.status_code < 500:
                    code = f"FEED_HTTP_{response.status_code}" if feed else "MEDIA_UNAVAILABLE"
                    raise MediaError(code, ErrorInfo(operation, response.status_code))
                response.raise_for_status()
                if response.status_code != 200:
                    raise MediaError("INCOMPLETE_RESPONSE", ErrorInfo(operation, response.status_code))
                output.seek(0)
                output.truncate()
                for block in response.iter_content(65536):
                    if time.monotonic() >= deadline or output.tell() + len(block) > limit:
                        raise MediaError("TRANSFER_LIMIT", ErrorInfo(operation))
                    output.write(block)
                if output.tell():
                    return response
        except requests.exceptions.SSLError as exc:
            raise MediaError("FEED_TLS_ERROR" if feed else "AUDIO_TLS_ERROR", network_error(operation, exc)) from None
        except requests.RequestException as exc:
            if attempt == 2:
                if exc.response is not None:
                    status = exc.response.status_code
                    raise MediaError(
                        f"FEED_HTTP_{status}" if feed else "DOWNLOAD_FAILED", ErrorInfo(operation, status)
                    ) from None
                code = "FEED_TIMEOUT" if isinstance(exc, requests.Timeout) else "FEED_CONNECTION_ERROR"
                raise MediaError(code if feed else "DOWNLOAD_FAILED", network_error(operation, exc)) from None
        if attempt < 2:
            time.sleep(2**attempt)
    raise MediaError("DOWNLOAD_FAILED", ErrorInfo(operation))


def _run(tool: str, args: list[str], deadline: float) -> bytes:
    executable = shutil.which(tool)
    if not executable:
        raise MediaError(f"MISSING_{tool.upper()}")
    try:
        return subprocess.run(  # noqa: S603
            [executable, "-v", "error", "-protocol_whitelist", "file,pipe", *args],
            timeout=max(1, min(300, deadline - time.monotonic())),
            capture_output=True,
            check=True,
            stdin=subprocess.DEVNULL,
        ).stdout
    except subprocess.SubprocessError:
        raise MediaError("INVALID_AUDIO") from None


def prepare(session: requests.Session, url: str, path: Path, volume: int, deadline: float) -> int | None:
    with path.open("wb") as audio:
        response = fetch(session, url, audio, 256 * 1024**2, deadline)
        if response.headers.get("Content-Type", "").lower().startswith(("text/", "application/json")):
            raise MediaError("INVALID_AUDIO")
    if volume:
        adjusted = path.with_suffix(".adjusted.mp3")
        _run("ffmpeg", ["-i", str(path), "-vn", "-af", f"volume={volume}dB", str(adjusted)], deadline)
        adjusted.replace(path)
    if not shutil.which("ffprobe"):
        return None
    duration = _run("ffprobe", ["-show_entries", "format=duration", "-of", "csv=p=0", str(path)], deadline)
    try:
        seconds = math.ceil(float(duration))
        if seconds <= 0:
            raise ValueError
        return seconds
    except (ValueError, OverflowError):
        raise MediaError("INVALID_AUDIO") from None
