# CLI

Both `tps` and `tonie-podcast-sync` invoke the same program. Use `tps COMMAND --help` for current options.

| Command | Purpose |
|---|---|
| `init` | Interactive sign-in and configuration |
| `validate`, `doctor` | Offline configuration and credential presence; doctor also checks runtime versions, audio tools and state directory access |
| `list`, `inspect` | Read Cloud inventory |
| `sync --dry-run` | Preview planned chapters without transfers of audio or Cloud writes |
| `sync --tonie ID` | Limit the run to an ID or unique configured name |
| `sync --verbose --no-progress` | Print the plan, durations and upload counts without a spinner |
| `status` | Read the local journal |
| `recover --tonie ID` | Reconcile an interrupted update |

Use `--json` on commands other than `init` for automation. `sync --report-file PATH` writes the run report atomically once a run completes. `TPS_CONFIG_DIR` selects another configuration directory.
See [operations](troubleshooting.md) for exit codes and recovery.
