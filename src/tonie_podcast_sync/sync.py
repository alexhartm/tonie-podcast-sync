"""Batch synchronization with one ordered commit per changed target."""

from __future__ import annotations

import tempfile
import time
from contextlib import nullcontext
from dataclasses import replace
from pathlib import Path
from typing import Self

import requests

from .cloud import CloudError, Inventory, TonieAPI
from .config import credentials
from .content import TonieContent, content, read_content, save_content
from .diagnostics import ErrorInfo, transcoding_error
from .domain import Episode, SyncJob, SyncPlan, TonieSnapshot
from .feeds import FeedSnapshot, parse_feed
from .media import MediaError, prepare
from .preparation import Progress, avoid_repeat, ordered, stage
from .recovery import finish, reconcile, signature
from .results import RunReport, Status, SyncResult
from .state import State
from .verification import verify

FeedCache = dict[str, FeedSnapshot | MediaError]


class TonieSync:
    def __init__(self, username: str, password: str, *, state_dir: Path | None = None, verify_seconds: int = 90):
        self.cloud = TonieAPI(username, password)
        self.session = requests.Session()
        self.directory = state_dir
        self.state = State(state_dir) if state_dir else None
        self.verify_seconds = verify_seconds

    @classmethod
    def from_env(cls, **kwargs) -> Self:
        return cls(*credentials({}), **kwargs)

    def __enter__(self) -> Self:
        return self

    def __exit__(self, *args) -> None:
        self.close()

    def close(self) -> None:
        self.session.close()
        self.cloud.close()

    def inspect(self, tonie_ids=None) -> Inventory:
        if self.state and self.state.records.get("cooldown", 0) > time.time():
            raise CloudError("RATE_LIMITED")
        self.cloud.deadline = time.monotonic() + 120
        return self.cloud.inventory(set(tonie_ids) if tonie_ids else None)

    def inspect_content(self, tonie_ids: list[str], *, offline: bool = False) -> dict[str, TonieContent]:
        if offline:
            return read_content(self.directory, tonie_ids) if self.directory else {}
        with self.state.lock() if self.state else nullcontext():
            if self.state:
                self.state.load()
            observed = {}
            for key, target in self.inspect(tonie_ids).items():
                recovery = reconcile(self.state, target, dry=True)
                if target.errors or (recovery and not recovery.ok):
                    continue
                observed[key] = content(target, self.directory)
                if self.directory:
                    save_content(self.directory, observed[key])
            return observed

    def recover(self, key: str, *, accept_current: bool = False) -> SyncResult:
        if not self.state:
            raise ValueError("Recovery requires a state directory")
        with self.state.lock():
            self.state.load()
            target = self.inspect([key]).get(key)
            if not target:
                raise CloudError("NOT_FOUND")
            if accept_current:
                if target.processing or target.errors:
                    raise CloudError("NOT_READY")
                result = finish(self.state, SyncResult(key, Status.UNCHANGED, "ACCEPTED", target))
            else:
                result = reconcile(self.state, target) or SyncResult(key, Status.UNCHANGED, "NO_PENDING_WRITE", target)
            return self._confirmed_content(result) if result.reason in {"RECOVERED", "ACCEPTED"} else result

    def sync(
        self,
        jobs: list[SyncJob],
        *,
        dry_run: bool = False,
        feeds: dict[str, FeedSnapshot] | None = None,
    ) -> RunReport:
        ids = {job.tonie_id for job in jobs}
        if not jobs or len(ids) != len(jobs):
            raise ValueError("Provide one job per target; use sources to combine feeds")
        started = time.monotonic()
        calls = self.cloud.calls
        uploads = self.cloud.upload_count
        cache: FeedCache = {}
        for url, feed in (feeds or {}).items():
            cache[url] = replace(feed, episodes=tuple(replace(e, source=url) for e in feed.episodes))
        with self.state.lock() if self.state else nullcontext():
            try:
                if self.state:
                    self.state.load()
                targets = self.inspect(ids)
            except (CloudError, OSError, ValueError) as exc:
                code, local = self._error(exc)
                info = exc.info if isinstance(exc, CloudError) else ErrorInfo("load_state")
                results = [
                    SyncResult(
                        j.tonie_id, Status.FAILED, code, error=info or ErrorInfo("list_tonies"), local_errors=local
                    )
                    for j in jobs
                ]
            else:
                self.cloud.deadline = started + 3600
                results = self._batch(jobs, targets, cache, dry_run)
            return RunReport(
                tuple(results),
                self.cloud.calls - calls,
                round(time.monotonic() - started, 2),
                self.cloud.upload_count - uploads,
            )

    def _batch(self, jobs: list[SyncJob], targets: Inventory, cache: FeedCache, dry: bool) -> list[SyncResult]:
        results = []
        stop = ""
        for job in jobs:
            target = targets.get(job.tonie_id)
            if not stop and time.monotonic() >= self.cloud.deadline:
                stop = "DEADLINE"
            if stop or not target:
                missing = "HOUSEHOLD_UNAVAILABLE" if targets.unavailable_households else "NOT_FOUND"
                code = stop or targets.failures.get(job.tonie_id, missing)
                info = ErrorInfo("batch_stopped") if stop else targets.household_error or ErrorInfo("list_tonies")
                results.append(SyncResult(job.tonie_id, Status.FAILED, code, target, error=info))
                continue
            progress = Progress(observation=target)
            uploads = self.cloud.upload_count
            try:
                result = self._one(job, target, cache, dry, progress)
            except Exception as exc:
                code, local = self._error(exc)
                info = exc.info if isinstance(exc, (CloudError, MediaError)) else None
                if isinstance(exc, CloudError) and code in {
                    "RATE_LIMITED",
                    "HTTP_401",
                    "LOGIN_FAILED",
                    "LOGIN_UNAVAILABLE",
                    "CLOUD_UNAVAILABLE",
                    "DEADLINE",
                }:
                    stop = code
                result = SyncResult(
                    job.tonie_id,
                    Status.FAILED,
                    code,
                    progress.observation,
                    progress.plan,
                    progress.feed,
                    error=info or ErrorInfo(progress.operation),
                    local_errors=progress.local_errors + local,
                )
            results.append(replace(result, uploads=self.cloud.upload_count - uploads))
        if not dry and not stop and time.monotonic() < self.cloud.deadline:
            verify(self.cloud, results, self.state, self.verify_seconds)
        if not dry:
            for i, (job, result) in enumerate(zip(jobs, results, strict=True)):
                results[i] = self._confirmed_content(result, job)
        return results

    def _confirmed_content(self, result: SyncResult, job: SyncJob | None = None) -> SyncResult:
        if not result.ok or not result.snapshot:
            return result
        item = content(result.snapshot, self.directory, job, result.feed)
        errors = result.local_errors
        if self.directory:
            try:
                save_content(self.directory, item)
            except OSError:
                errors = (*errors, "save_content")
        return replace(result, content=item, local_errors=errors)

    def _error(self, exc: Exception) -> tuple[str, tuple[str, ...]]:
        if isinstance(exc, CloudError):
            local = self.state.cooldown(exc.retry_after) if self.state and exc.retry_after else ()
            return exc.code, local
        if isinstance(exc, MediaError):
            return str(exc), ()
        name = type(exc).__name__
        return (name if isinstance(exc, (OSError, ValueError)) else f"INTERNAL_{name}"), ()

    def _feeds(self, job: SyncJob, cache: FeedCache, dry: bool) -> dict[str, FeedSnapshot]:
        inputs = {}
        for source in job.inputs:
            if source.url not in cache:
                try:
                    cache[source.url] = parse_feed(
                        source.url,
                        self.session,
                        min(self.cloud.deadline, time.monotonic() + 120),
                        self.directory / "feeds" if self.directory and not dry else None,
                    )[0]
                except (MediaError, OSError, ValueError) as exc:
                    cache[source.url] = (
                        MediaError(str(exc), exc.info)
                        if isinstance(exc, MediaError)
                        else MediaError(type(exc).__name__)
                    )
            feed = cache[source.url]
            if isinstance(feed, MediaError):
                raise feed
            inputs[source.url] = feed
        return inputs

    def _one(self, job: SyncJob, target: TonieSnapshot, cache: FeedCache, dry: bool, progress: Progress) -> SyncResult:
        recovery = reconcile(self.state, target, dry=dry)
        if recovery:
            return recovery
        key = job.tonie_id
        progress.operation = "fetch_feed"
        feeds = self._feeds(job, cache, dry)
        progress.operation = "select_episodes"
        pool = ordered(job, feeds)
        feed = (
            next(iter(feeds.values()))
            if len(feeds) == 1
            else FeedSnapshot(" / ".join(f.title for f in feeds.values()), tuple(pool), "")
        )
        progress.feed = feed
        progress.plan = plan = avoid_repeat(job, target, pool)
        if not plan.entries:
            raise MediaError("NO_FIT")
        if not plan.changed:
            if target.errors:
                raise MediaError("TRANSCODING_FAILED", transcoding_error("check_target", target.errors))
            return SyncResult(key, Status.UNCHANGED, "", target, plan, feed)
        if dry:
            return SyncResult(key, Status.PLANNED, "", target, plan, feed)
        deadline = min(self.cloud.deadline, time.monotonic() + 900)

        def download(ep: Episode, path: Path) -> int | None:
            return prepare(self.session, ep.url, path, job.volume_db, deadline)

        progress.operation = "prepare_audio"
        with tempfile.TemporaryDirectory(dir=self.directory, prefix="audio-") as tmp:
            (Path(tmp) / ".tps-staging").touch()
            plan, files, fallback = stage(job, progress, pool, Path(tmp), download)
            progress.plan = plan
            if not plan.changed:
                return SyncResult(key, Status.UNCHANGED, "", target, plan, feed)
            progress.operation = "upload_audio"
            payload, expected = self._upload(job, plan, files)
        pending = SyncResult(key, Status.PENDING, "", target, plan, feed, expected, fallback=fallback)
        return self._commit(target, payload, pending, progress)

    def _commit(
        self, target: TonieSnapshot, payload: list[dict], pending: SyncResult, progress: Progress
    ) -> SyncResult:
        progress.operation = "check_target"
        before = signature(target)
        current = self.cloud.read(target)
        progress.observation = current
        if current.processing or current.errors != target.errors or signature(current) != before:
            raise CloudError("CONCURRENT_EDIT")
        if self.state:
            progress.operation = "save_state"
            self.state.begin(target.id, before, pending.expected, fallback=pending.fallback)
        progress.operation = "update_chapters"
        try:
            response = self.cloud.commit(target, payload)
        except CloudError as exc:
            if exc.code == "UNCERTAIN":
                return replace(
                    pending,
                    status=Status.UNKNOWN,
                    reason="UNCERTAIN",
                    snapshot=current,
                    error=exc.info or ErrorInfo("update_chapters"),
                )
            try:
                if self.state:
                    self.state.save(target.id, {})
            except OSError:
                progress.local_errors = ("save_state",)
            raise
        return replace(pending, snapshot=response, reason="TRANSCODING" if response.processing else "")

    def _upload(self, job: SyncJob, plan: SyncPlan, files: dict[str, Path]) -> tuple[list[dict], list[dict]]:
        """Keep temporary upload references out of the recovery journal."""
        payload = []
        expected = []
        for entry in plan.entries:
            if entry.chapter:
                payload.append(entry.chapter.payload())
                expected.append({"title": entry.title, "id": entry.chapter.id})
                continue
            ep = entry.episode
            if not ep:
                raise ValueError("Missing episode")
            audio_key = ep.key(job)
            payload.append(
                {
                    "file": self.cloud.upload(files[audio_key]),
                    "title": ep.label,
                    "type": "file",
                    "additionalData": {"tps": audio_key, "episode": ep.identity(job)},
                }
            )
            expected.append({"title": ep.label, "tps": audio_key})
        return payload, expected
