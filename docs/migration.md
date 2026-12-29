# Migrating from v3 to v4

Python 3.11 or newer is required. Back up your settings and preview the first run.
Unknown options and invalid minute limits now fail validation. Arbitrary Dynaconf extensions are no longer supported.
Volume adjustment fails when FFmpeg is unavailable. Use JSON instead of parsing text logs.

Existing installations can keep `~/.toniepodcastsync/`. TPS prefers `~/.config/tonie-podcast-sync/settings.toml` when both files exist. Nothing moves automatically.

If you mount your configuration at `/config` in a container, set `TPS_CONFIG_DIR=/config` explicitly. TPS no longer probes that path.

To migrate, pause scheduled runs and move the **whole directory**, including `.secrets.toml` and `state/`, into the [new location](configuration.md). Check for an existing destination first. Update any explicit paths in your scheduler, then run `tps doctor`, `tps validate` and `tps sync --dry-run` before resuming.

`tonie-podcast-sync`, `create-settings-file`, `list-tonies` and `update-tonies`
remain available. Select a unique configured name or ID. Random mode reshuffles
on each invocation, so a preview can differ from the actual sync.
Measured durations and replacement downloads can change the final selection.

## Python integrations

Use one job per target in a batch. To combine several feeds on a target,
use [ordered sources](python.md) for a single chapter update.
Append budgets apply to additions, capped by remaining space.

For dashboards, use `report.content` and `read_content`. `client.inspect(ids)` returns a dictionary keyed by Tonie ID with `failures` for invalid snapshots.
The v3 `ToniePodcastSync` adapter supports `get_tonies`, overview and sync,
but returns v4 snapshots; private HTTP and mutable episode internals have changed.
Replace `ToniePodcastSync(user, pwd).sync_podcast_to_tonie(Podcast(url), key, wipe=False)`
with `client.sync([SyncJob(key, url, mode=SyncMode.APPEND)])` and check `report.exit_code`.
Import `SyncMode` from `tonie_podcast_sync`. Read `image`, `updated` and `processing`
instead of `imageUrl`, `lastUpdate` and `transcoding`.
Legacy chapters without episode keys cannot be distinguished reliably by feed.
Append may add a duplicate on migration.
