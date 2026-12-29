"""Optional, private per-installation state for one-shot jobs."""

import json
import os
import shutil
import sys
import tempfile
import time
from contextlib import contextmanager
from pathlib import Path

if sys.platform == "win32":
    import msvcrt
else:
    import fcntl


def atomic_write(path: Path, data: bytes):
    path.parent.mkdir(parents=True, exist_ok=True, mode=0o700)
    with tempfile.NamedTemporaryFile(dir=path.parent, delete=False) as f:
        temp = Path(f.name)
        try:
            f.write(data)
            f.flush()
            os.fsync(f.fileno())
            f.close()
            temp.replace(path)
        finally:
            temp.unlink(missing_ok=True)


class State:
    def __init__(self, directory: Path):
        directory.mkdir(mode=0o700, parents=True, exist_ok=True)
        self.path = directory / "sync.json"
        self.records: dict = {}
        self._unsaved_cooldown = 0.0

    @contextmanager
    def lock(self):
        """Closing the file releases the OS lock, even on process termination."""
        with self.path.with_suffix(".lock").open("a+b") as handle:
            handle.seek(0)
            try:
                if sys.platform == "win32":
                    msvcrt.locking(handle.fileno(), msvcrt.LK_NBLCK, 1)
                else:
                    fcntl.flock(handle, fcntl.LOCK_EX | fcntl.LOCK_NB)
            except OSError as exc:
                raise BlockingIOError("Could not lock sync state") from exc
            for path in self.path.parent.glob("audio-*"):
                if path.is_dir() and not path.is_symlink() and (path / ".tps-staging").is_file():
                    shutil.rmtree(path)
            yield

    def load(self):
        try:
            data = json.loads(self.path.read_bytes())
            if data["schema"] != 1 or not isinstance(data["records"], dict):
                raise ValueError
            self.records = data["records"]
        except FileNotFoundError:
            self.records = {}
        except (ValueError, KeyError, TypeError):
            raise ValueError("Invalid sync journal; inspect before resetting") from None
        if self._unsaved_cooldown > time.time():
            self.records["cooldown"] = max(self.records.get("cooldown", 0), self._unsaved_cooldown)

    def begin(self, key: str, before: str, expected: list[dict], *, fallback: bool) -> None:
        self.save(
            key, {"pending": True, "before": before, "expected": expected, "at": time.time(), "fallback": fallback}
        )

    def confirm(self, key: str) -> None:
        self.save(key, {"confirmed_at": time.time()})

    def cooldown(self, seconds: int) -> tuple[str, ...]:
        until = time.time() + seconds
        try:
            self.save("cooldown", until)
        except OSError:
            self._unsaved_cooldown = until
            self.records["cooldown"] = until
            return ("save_cooldown",)
        return ()

    def save(self, key: str, value):
        records = {**self.records, key: value}
        atomic_write(self.path, json.dumps({"schema": 1, "records": records}).encode())
        self.records = records
