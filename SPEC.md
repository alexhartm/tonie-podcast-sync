# tonie-podcast-sync

This is the authoritative specification of observable behavior. The [CLI](docs/cli.md),
[configuration](docs/configuration.md) and [Python](docs/python.md) references describe how to use it.

## Reliability and stability

**R1 — Protect existing content.** Only an explicit sync may write to the Cloud.
Preview must work without audio transfers or Cloud writes. Never clear a Tonie
as an intermediate step, publish an empty or incomplete update, or overwrite
detected concurrent edits. If a download fails, use a suitable alternative
and report the substitution, or leave the playlist intact.

**R2 — Verify and recover.** Confirm an update only after the Cloud reports the
intended chapters in order and processing has completed without errors.
Distinguish pending, uncertain and failed outcomes. Never blindly repeat an
uncertain write. With persistent state, prevent overlapping runs, reconcile
interrupted updates across restarts and require explicit acceptance of conflicts.
When a previous update is verified during recovery, report it as recovered
and leave fresh selection for that Tonie's next sync.
Report active Cloud processing as `pending` with reason `TRANSCODING`.
Track substitutions independently through verification and recovery.

**R3 — Run unattended.** Isolate failures to affected Tonies. Bound retries and
transfer time, respect service rate limits and avoid redundant feed and audio
transfers. Each sync checks current sources for ready targets, sharing a feed
within the batch. Previous successes never suppress a new selection. Random
order is shuffled afresh. An unchanged playlist requires no Cloud writes.
A feed or audio deadline must not block independent targets or verification
of earlier writes. Global deadlines and Cloud cooldowns still apply.

## User capabilities

**R4 — Configure and sync.** Support interactive setup, persistent settings,
environment overrides and offline validation. Discover Creative Tonies and
select them by ID or unique configured name. Support CLI and Python automation
with per-Tonie settings, including optional volume adjustment. Diagnose invalid
inputs without exposing credentials, upload tickets or signed URLs.
`parse_settings(text)` validates a TOML draft with the same job rules as the
CLI, without credentials, environment overrides, filesystem or network access.
Report the first invalid setting with a safe code and field path, and TOML
syntax coordinates when available. Preserve CLI `INVALID_SETTINGS` and exit 2.

**R5 — Choose episodes.** Accept ordered sources from remote RSS, local feed
files or caller-supplied episodes. Ignore duplicate episode identities per source.
Support newest first (default), oldest first and random order. In random order,
avoid repeating the first unpinned title at its previous position when possible.
Match title substrings case-insensitively across equivalent Unicode forms.
Pins come first and bypass filters; otherwise exclusions override inclusions
and duration bounds are inclusive. Randomization preserves pin order.

**R6 — Fit the playlist.** Allow users to refresh a playlist or keep existing
chapters and add new episodes. Honor source order, source and target time
budgets, and Cloud capacity (90 minutes, 250 chapters), including for pins.
Account for retained chapters and revise the selection when actual durations
become available.

**R7 — Report and inspect.** Provide human-readable diagnostics and machine-readable
results in input order, with per-target outcomes, reasons and an overall exit code.
Expose confirmed chapters in playback order with durations and available episode
metadata after sync, through read-only inspection and offline from persistent state.
An unresolved update must preserve the last confirmed offline content.
Explicit recovery refreshes offline content only for `RECOVERED` and `ACCEPTED`,
using the observed chapters and available cached metadata without extra requests.
`read_status(directory)` exposes journal timestamps, pending flags and cooldown
offline without creating files or directories. A missing journal is empty.
Inspection must withhold conflicting observations until recovery. Report
local persistence failures separately with a nonzero exit code, preserving
verified Cloud results and continuing to report other targets.

**R8 — Diagnose failures.** Identify the failed operation per target, with HTTP
status when available and local explanations for recognized service codes.
Preserve the latest available plan, observation and successful upload count,
including on failure. A plan is never evidence of a confirmed update.
Diagnostics must not cause extra requests or expose raw service messages,
request bodies, credentials, upload tickets or signed URLs.

Run the acceptance examples with `uv run pytest -m acceptance`.
