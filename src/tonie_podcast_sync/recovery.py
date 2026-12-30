"""Reconcile uncertain writes before consulting a feed or attempting another write."""

import time
from dataclasses import replace

from .diagnostics import ErrorInfo, transcoding_error
from .domain import TonieSnapshot, digest
from .results import Status, SyncResult
from .state import State


def signature(target: TonieSnapshot) -> str:
    return digest(target.household, target.id, *(f"{c.id}:{c.title}" for c in target.chapters))


def matches(target: TonieSnapshot, expected: list[dict]) -> bool:
    if len(expected) != len(target.chapters):
        return False
    for wanted, c in zip(expected, target.chapters, strict=True):
        if wanted["title"] != c.title:
            return False
        if "id" in wanted:
            if wanted["id"] != c.id:
                return False
        elif wanted["tps"] != c.data.get("tps"):
            return False
    return True


def finish(state: State | None, result: SyncResult) -> SyncResult:
    """A journal failure must not change an already known Cloud outcome."""
    if state:
        try:
            if result.ok:
                state.confirm(result.tonie_id)
            else:
                state.save(result.tonie_id, {})
        except OSError:
            return replace(result, local_errors=(*result.local_errors, "save_state"))
    return result


def reconcile(state: State | None, target: TonieSnapshot, *, dry: bool = False) -> SyncResult | None:
    key = target.id
    record = state.records.get(key, {}) if state else {}
    fallback = record.get("fallback", False)
    if target.processing:
        return SyncResult(key, Status.PENDING, "TRANSCODING", target, fallback=fallback)
    if not state or not record.get("pending"):
        return None
    if target.errors:
        result = SyncResult(
            key,
            Status.FAILED,
            "TRANSCODING_FAILED",
            target,
            error=transcoding_error("recover", target.errors),
            fallback=fallback,
        )
        return result if dry else finish(state, result)
    if matches(target, record["expected"]):
        status = Status.DEGRADED if fallback else Status.UPDATED
        result = SyncResult(key, status, "RECOVERED", target, fallback=fallback)
        return result if dry else finish(state, result)
    if record["before"] != signature(target) or time.time() < record["at"] + 300:
        return SyncResult(key, Status.UNKNOWN, "CHECK_JOURNAL", target, error=ErrorInfo("recover"), fallback=fallback)
    if not dry:
        state.save(key, {})
    return None
