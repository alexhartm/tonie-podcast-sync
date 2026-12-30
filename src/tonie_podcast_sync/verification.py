"""One read per household per verification round, with bounded backoff."""

import time
from dataclasses import replace

from .cloud import CloudError, TonieAPI
from .diagnostics import ErrorInfo, transcoding_error
from .recovery import finish, matches
from .results import Status, SyncResult
from .state import State


def verify(cloud: TonieAPI, results: list[SyncResult], state: State | None, seconds: int) -> None:
    pending = {i for i, r in enumerate(results) if r.expected}
    deadline = min(cloud.deadline, time.monotonic() + seconds)
    delay = 5
    while pending:
        if time.monotonic() < deadline:
            time.sleep(min(delay, max(0, deadline - time.monotonic())))
        try:
            targets = cloud.inventory({results[i].tonie_id for i in pending})
        except Exception as exc:
            code = exc.code if isinstance(exc, CloudError) else type(exc).__name__
            local = state.cooldown(exc.retry_after) if state and isinstance(exc, CloudError) and exc.retry_after else ()
            info = exc.info if isinstance(exc, CloudError) else None
            if info and info.operation == "list_tonies":
                info = replace(info, operation="verify_chapters")
            for i in pending:
                results[i] = replace(
                    results[i],
                    status=Status.UNKNOWN,
                    reason=code,
                    error=info or ErrorInfo("verify_chapters"),
                    local_errors=local,
                )
            return
        for i in pending.copy():
            r = results[i]
            t = targets.get(r.tonie_id)
            if not t:
                info = targets.household_error or ErrorInfo("verify_chapters")
                results[i] = replace(
                    r,
                    status=Status.UNKNOWN,
                    reason="SNAPSHOT_UNAVAILABLE",
                    error=replace(info, operation="verify_chapters"),
                )
                continue
            if t.processing:
                results[i] = replace(r, status=Status.PENDING, reason="TRANSCODING", snapshot=t, error=None)
                continue
            if t.errors:
                results[i] = replace(
                    r,
                    status=Status.FAILED,
                    reason="TRANSCODING_FAILED",
                    snapshot=t,
                    error=transcoding_error("verify_chapters", t.errors),
                )
            elif matches(t, r.expected):
                status = Status.DEGRADED if r.fallback else Status.UPDATED
                results[i] = replace(
                    r, status=status, snapshot=t, error=None, reason="FALLBACK" if status == Status.DEGRADED else ""
                )
            else:
                results[i] = replace(
                    r,
                    status=Status.UNKNOWN,
                    reason="MISMATCH",
                    snapshot=t,
                    error=r.error or ErrorInfo("verify_chapters"),
                )
                continue
            results[i] = finish(state, results[i])
            pending.remove(i)
        if time.monotonic() >= deadline:
            break
        delay = min(delay * 2, 30)
