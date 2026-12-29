# Settings reference

`tps init` creates `~/.config/tonie-podcast-sync/settings.toml` by default.
Run `tps doctor` to see the active directory.

1. A nonempty `TPS_CONFIG_DIR` selects a directory explicitly, even if it is empty.
2. Otherwise, TPS checks `$XDG_CONFIG_HOME/tonie-podcast-sync/settings.toml`. If `XDG_CONFIG_HOME` is unset, empty or relative, its default is `~/.config`.
3. Finally, TPS checks `~/.toniepodcastsync/settings.toml` for [existing installations](migration.md).

The first matching file wins. An invalid file causes an error. TPS reads `.secrets.toml` only from the same directory and defaults to `state/` there.

Use a `[creative_tonies.ID]` table for each target from `tps list`. Unknown keys are rejected.

| Setting | Meaning and default |
|---|---|
| `name` | Optional name for CLI selection |
| `podcast` | RSS URL or local feed XML file |
| `maximum_length` | 1–90 minutes, default 90 |
| `episode_sorting` | `by_date_newest_first` (default), `by_date_oldest_first`, `random` |
| `episode_min_duration_sec`, `episode_max_duration_sec` | Inclusive limits, default 0 and 5400 |
| `included_title_strings` | Match any listed substring; empty includes all |
| `excluded_title_strings` | Reject any listed substring, even on an include match |
| `pinned_episode_names` | Prioritize matching episodes before ordinary filters |
| `volume_adjustment` | Integer gain in dB, default 0 |
| `wipe` | `true` replaces the playlist; `false` keeps chapters and budgets additions |

Title matching ignores case and normalizes Unicode. **Pins bypass exclusions, inclusions and episode duration filters.** They still obey playlist limits. In random mode pins retain feed order.
For multiple feeds use `sources` in place of `podcast` and move selection settings into each source. Keep `volume_adjustment`, `name` and `wipe` on the target.

## Credentials and environment

Environment credentials take precedence:
`TPS_TONIE_CLOUD_ACCESS__USERNAME` / `TPS_TONIE_CLOUD_ACCESS__PASSWORD`,
then the single-underscore forms, then `TONIE_USERNAME` / `TONIE_PASSWORD`,
then `TONIE_USER` / `TONIE_PWD`. Use `TPS_CREATIVE_TONIES__ID__OPTION`
for per-target overrides. The loader supports TOML values and plain strings.

## Examples

Random stories, appended within the remaining capacity:

```toml
[creative_tonies.BEDTIME]
podcast = "https://example.org/stories.xml"
episode_sorting = "random"
included_title_strings = ["story", "sleep"]
excluded_title_strings = ["trailer"]
wipe = false
maximum_length = 30
```

Two feeds, one ordered update:

```toml
[creative_tonies.MORNING]
maximum_length = 60

[[creative_tonies.MORNING.sources]]
podcast = "https://example.org/news.xml"
maximum_length = 15

[[creative_tonies.MORNING.sources]]
podcast = "https://example.org/music.xml"
maximum_length = 45
episode_min_duration_sec = 120
```
