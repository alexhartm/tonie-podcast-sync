"""Choose and measure a full playlist before making any Cloud changes."""

from collections.abc import Callable
from dataclasses import dataclass, replace
from pathlib import Path

from .diagnostics import ErrorInfo
from .domain import (
    Episode,
    EpisodeSorting,
    SyncJob,
    SyncPlan,
    TonieSnapshot,
    allowed,
    candidates,
    folded,
    plan_sync,
)
from .feeds import FeedSnapshot
from .media import MediaError


def ordered(job: SyncJob, feeds: dict[str, FeedSnapshot]) -> list[Episode]:
    result: list[Episode] = []
    for source in job.inputs:
        group = candidates(feeds[source.url].episodes, source.selection)
        if not group:
            raise MediaError("NO_EPISODES")
        result.extend(group)
    return result


def avoid_repeat(job: SyncJob, target: TonieSnapshot, pool: list[Episode], *, filling: bool = False) -> SyncPlan:
    plan = plan_sync(job, target, pool, filling=filling)
    for source in job.inputs:
        policy = source.selection
        if policy.sorting != EpisodeSorting.RANDOM:
            continue

        def eligible(ep: Episode, src=source, settings=policy) -> bool:
            return (ep.source or job.feed_url) == src.url and not any(
                folded(s) in folded(ep.title) for s in settings.pinned_titles
            )

        for index, entry in enumerate(plan.entries):
            if not entry.episode or not eligible(entry.episode):
                continue
            if index >= len(target.chapters) or folded(entry.title) != folded(target.chapters[index].title):
                break
            i = pool.index(entry.episode)
            for j in range(i + 1, len(pool)):
                other = pool[j]
                if not eligible(other) or folded(other.label) == folded(entry.title):
                    continue
                pool[i], pool[j] = other, pool[i]
                trial = plan_sync(job, target, pool, filling=filling)
                if index < len(trial.entries) and trial.entries[index].episode == other:
                    plan = trial
                    break
                pool[i], pool[j] = pool[j], pool[i]
            break
    return plan


@dataclass
class Progress:
    """Keep the last attempted plan available if a later step fails."""

    operation: str = "recover"
    plan: SyncPlan | None = None
    feed: FeedSnapshot | None = None
    observation: TonieSnapshot | None = None
    local_errors: tuple[str, ...] = ()


def stage(
    job: SyncJob,
    progress: Progress,
    pool: list[Episode],
    directory: Path,
    download: Callable[[Episode, Path], int | None],
) -> tuple[SyncPlan, dict[str, Path], bool]:
    plan = progress.plan
    if not plan:
        raise ValueError("Missing plan")
    last_error: ErrorInfo | None = None
    files: dict[str, Path] = {}
    failed: set[str] = set()
    required = {e.identity(job) for e in plan.downloads}
    required_sources = {e.source for e in plan.downloads}
    policies = {s.url: s.selection for s in job.inputs}
    while True:
        ep = next((e for e in plan.downloads if e.key(job) not in files), None)
        if not ep:
            replacements = {e.identity(job) for e in plan.downloads} - required
            if (
                not plan.entries
                or len(failed & required) > len(replacements)
                or (failed and not required_sources.issubset({e.source for e in plan.downloads}))
            ):
                raise MediaError("NO_REPLACEMENT", last_error)
            return plan, files, bool(failed)
        path = directory / f"{ep.key(job)}.mp3"
        progress.plan = plan
        try:
            measured = download(ep, path)
            if not measured and not ep.seconds:
                raise MediaError("DURATION_UNKNOWN")
        except MediaError as exc:
            last_error = exc.info
            failed.add(ep.identity(job))
            if len(failed) >= 3 or str(exc).startswith(("MISSING_", "DEADLINE", "TRANSFER_LIMIT")):
                raise
            pool.remove(ep)
        else:
            files[ep.key(job)] = path
            if measured and measured != ep.seconds:
                actual = replace(ep, seconds=measured)
                if allowed(actual, policies[ep.source or job.feed_url]):
                    pool[pool.index(ep)] = actual
                else:
                    pool.remove(ep)
        plan = avoid_repeat(job, plan.target, pool, filling=bool(failed))
