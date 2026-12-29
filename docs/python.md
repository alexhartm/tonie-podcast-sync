# Python API

Install `tonie-podcast-sync` in your project with `uv add tonie-podcast-sync`. Set the [environment credentials](configuration.md#credentials-and-environment) for `from_env`.

Use one job per target. Each source has its own filters and time limit. Sources consume the total budget in declaration order.

```python
from pathlib import Path
from tonie_podcast_sync import PodcastSource, SelectionPolicy, SyncJob, TonieSync, read_content

jobs = [
    SyncJob(
        "ID",
        max_minutes=60,
        sources=(
            PodcastSource("https://example.org/news.xml", 15),
            PodcastSource("https://example.org/stories.xml", 45, SelectionPolicy(included_titles=("bedtime",))),
        ),
    )
]
state = Path("state")
with TonieSync.from_env(state_dir=state) as client:
    report = client.sync(jobs, dry_run=True)
    report.write_json(Path("last-run.json"))
    print(report.exit_code)
    observed = client.inspect_content(["ID"])

saved = read_content(state, ["ID"])
```

Remove `dry_run=True` to apply the playlist. `report.content` contains confirmed `TonieContent` objects keyed by ID; each `SyncedChapter` includes Cloud duration, title and available episode metadata.
Treat absent targets as unverified. `read_content` requires neither credentials nor a connection.

Each `sync` call checks shared feeds once per batch and makes a fresh random
selection where configured. Pass a subset of `jobs` to update specific Tonies.

For failures, inspect `result.reason` and `result.error` (`ErrorInfo`) in
`report.results`. Use `result.plan`, `result.planned_seconds`, `result.uploads`
and `result.reused_chapters` for [diagnostics](troubleshooting.md#diagnose-a-failed-sync).
Use `report.as_dict()` for serialization.

`result.ok` reflects the sync outcome. Check `report.exit_code` for overall
success, including local writes. `result.local_errors` lists failed local
operations. `inspect_content()` omits unresolved conflicts and preserves the
last confirmed offline content.

For custom selection across Tonies pass `feeds={source_url: FeedSnapshot(title, episodes, cover)}` to `sync`. Build a different tuple of `Episode` objects per source and keep the source identifiers stable. Use HTTP(S) media URLs. The planner still applies sorting, limits and duplicate checks. Local MP3 transfer is not included.
