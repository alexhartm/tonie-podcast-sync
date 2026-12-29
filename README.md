# tonie-podcast-sync

Sync podcast episodes to Creative Tonies from the command line or Python.

## Quick start

Install from [PyPI](https://pypi.org/project/tonie-podcast-sync/) with [uv](https://docs.astral.sh/uv/):

```sh
uv tool install tonie-podcast-sync
tps init
tps sync --dry-run
```

In `tps init`, paste a podcast RSS URL for each Tonie you want to update.
Try `https://feeds.br.de/checkpod-der-podcast-mit-checker-tobi/feed.xml`.

Check the preview. The default **replaces existing chapters**. When ready, run `tps sync`.
To refresh the Toniebox, remove the Tonie and hold an ear for three seconds until the signal.

Python 3.11+ is required. See [installation](https://alexhartm.github.io/tonie-podcast-sync/latest/installation/) for pip and FFmpeg.
Upgrading from v3? Read the [migration guide](https://alexhartm.github.io/tonie-podcast-sync/latest/migration/).

## Choose episodes

Edit `~/.config/tonie-podcast-sync/settings.toml`. Run `tps doctor` to check the active directory.
Replace `YOUR_ID` with the ID from `tps list`.
This example appends random episodes and keeps existing chapters:

```toml
[creative_tonies.YOUR_ID]
podcast = "https://feeds.br.de/checkpod-der-podcast-mit-checker-tobi/feed.xml"
maximum_length = 45
episode_sorting = "random"
excluded_title_strings = ["trailer"]
wipe = false
```

You can [combine feeds, filter by title and pin favorites](https://alexhartm.github.io/tonie-podcast-sync/latest/configuration/).
Pins override ordinary filters.

## Automation

Schedule a daily run with [systemd](https://alexhartm.github.io/tonie-podcast-sync/latest/automation/).
Each sync checks the feeds again. Unchanged playlists need no uploads.
Random mode reshuffles on every run, so a second sync can change the selection.
Use `tps status` and the [recovery guide](https://alexhartm.github.io/tonie-podcast-sync/latest/troubleshooting/) after an interrupted update.

[Python API](https://alexhartm.github.io/tonie-podcast-sync/latest/python/) · [Contributing](https://alexhartm.github.io/tonie-podcast-sync/latest/contributing/)

This independent project is unaffiliated with tonies. Use only material you are entitled to upload.

## Contributors

[Alexander Hartmann](https://github.com/alexhartm), [Wilhelmsson177](https://github.com/Wilhelmsson177),
[Malte Bär](https://cv.maltebaer.vercel.app/), [Valentin v. Seggern](https://github.com/einvalentin),
[stefan14808](https://github.com/stefan14808), [GoldBrickLemon](https://github.com/goldbricklemon),
[Andrew Kehrig](https://github.com/Andrewpk) and [Markus Kurde](https://github.com/mkurde).

Earlier versions used [tonie_api](https://github.com/moritzj29/tonie_api). Thanks to
[Tobias Raabe](https://tobiasraabe.github.io/blog/how-to-download-files-with-python.html) and
[Matthew Wimberly](https://codeburst.io/building-an-rss-feed-scraper-with-python-73715ca06e1f) for their guides.
