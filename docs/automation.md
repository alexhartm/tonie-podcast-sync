# Scheduled updates with systemd

After an interactive setup, create `~/.config/systemd/user/tps.service`:

```ini
[Unit]
Description=Update Creative Tonies

[Service]
Type=oneshot
UMask=0077
TimeoutStartSec=70min
ExecStart=%h/.local/bin/tps sync --report-file %E/tonie-podcast-sync/last-run.json
```

Save `tps.timer` in the same directory:

```ini
[Timer]
OnCalendar=*-*-* 17:50:00
Persistent=true

[Install]
WantedBy=timers.target
```

Adjust the executable path for your installation. Run `systemctl --user daemon-reload` and `systemctl --user enable --now tps.timer`. For logged-out operation enable lingering for the service user. Inspect failures with `journalctl --user -u tps.service` and [the recovery guide](troubleshooting.md).

`Persistent=true` catches up after downtime. Both a catch-up and the next
scheduled run can reshuffle random playlists on the same day. To retry one
failed target, use `tps sync --tonie ID`.

## Containers

The [community Docker image](https://github.com/goldbricklemon/docker-tonie-podcast-sync) is maintained separately. Check its installed version and entrypoint before using v4 commands.
Mount a private writable directory at `/config`, set `TPS_CONFIG_DIR=/config` and persist its `state` subdirectory across container restarts.
Run `tps validate` and `tps sync --dry-run` before scheduling updates.
Use `--json` for integrations that previously parsed text logs. `TPS_SOFT_WRAP=false` disables soft wrapping.
