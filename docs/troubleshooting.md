# Reports and recovery

The CLI stores its journal, feed cache, lock and temporary audio under `state` in the configuration directory. Python clients opt in with `state_dir`. Use a separate directory for each account.

`sync --json` returns schema 1 with per-target results, Cloud requests, duration, uploads, reused chapters and verification counts. Errors before a run have `error`, `detail` and `exit_code`.
Exit 0 includes dry-run plans and verified fallback (`degraded`); 1 covers failures, local write errors, pending transcoding and unknown outcomes; 2 indicates invalid settings or arguments.

Keep the state directory private. Dry runs can create a lock file.
`tps status` shows journal entries, including the time of the last confirmed update.
An unchanged sync leaves that timestamp alone.

## Diagnose a failed sync

Read the saved report before retrying. Each result includes `reason` and, on
failure, `error.operation`. For example, HTTP 400 at `request_upload` means
the Cloud rejected the upload request; at `update_chapters` it rejected the
playlist. `upload_audio` refers to storage. `batch_stopped` means TPS skipped
this target after an earlier failure.

`error.http_status`, `service_code` and `detail` are optional. TPS translates
recognized Cloud codes locally, including `tooLong` (over 90 minutes) and
`chapterTitleTooLong` (over 128 characters). Unknown response text is discarded.

`observed` is the latest available snapshot, which may predate the attempt.
`desired`, `planned_seconds` and `reused_chapters` describe the plan, including
estimates for unmeasured audio. `uploads` counts successful file transfers
even if the chapter update failed. Check `status` before assuming success.
Reports contain chapter titles and IDs; keep them private.

Check `local_errors` even on verified targets. `save_state`, `save_cooldown`
and `save_content` indicate a journal, cooldown or offline cache write failure.
Check disk space and permissions before retrying. A verified update already
reached the Cloud. Use `tps status` and `tps recover --tonie ID` for open
entries. If `--report-file` fails, `--json` still prints the results with
`save_report` in the top-level `local_errors`.

## Common issues

- `FEED_HTTP_*`, `FEED_TIMEOUT`, `FEED_CONNECTION_ERROR`: check the direct RSS URL and network. For `FEED_TLS_ERROR`, check the certificate chain and system clock.
- `FEED_INVALID_XML`, `FEED_EMPTY`, `FEED_NO_USABLE_EPISODES`: check RSS syntax, titles and audio enclosures.
- `RATE_LIMITED`: respect the journal cooldown. Avoid rapid retries.
- `DEADLINE`: a slow feed or audio transfer affects only its targets. A global timeout stops the batch.
- `TRANSCODING`: the Cloud is still processing. `fallback` records whether a replacement episode was selected.
- `RECOVERED`: TPS verified an interrupted update and finished that target without another write. The next sync checks its feeds again.
- `PENDING` or `CHECK_JOURNAL`: run `tps status` and `tps list`, then `tps recover --tonie ID`. Wait for transcoding. For conflicting manual edits, inspect the chapters before explicitly accepting them with `tps recover --tonie ID --accept-current`. This updates local state only; future syncs still apply configured replacement rules.

Use the same `--state-dir` for sync, status and recovery. Keep the last confirmed dashboard content when verification is incomplete.

## How verification works

TPS stages audio, checks for concurrent edits, then sends one ordered
chapter list using [REST v2](https://api.tonie.cloud/v2/doc/). A final
read checks chapter order, existing IDs, new episode keys and transcoding
errors. Cloud verification does not establish physical box playback.
The API offers no documented compare-and-swap or rollback. Avoid manual
edits during a sync. A timeout after a write triggers reads only.
