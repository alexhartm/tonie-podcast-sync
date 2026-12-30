# Installation

## Install from PyPI with uv

Install the CLI from [PyPI](https://pypi.org/project/tonie-podcast-sync/) with [uv](https://docs.astral.sh/uv/getting-started/installation/):

```sh
uv tool install tonie-podcast-sync
tps --version
```

TPS requires Python 3.11 or newer. Debian Bookworm's Python 3.11 is sufficient.
To let uv provision a specific Python version, add `--python 3.14` to the install command.

## Install from the repository with uv

Use this option to try changes that are not on PyPI yet:

```sh
git clone https://github.com/alexhartm/tonie-podcast-sync.git
cd tonie-podcast-sync
uv tool install .
tps --version
```

## Install with pip

If you prefer pip, run this in an active virtual environment:

```sh
python -m pip install tonie-podcast-sync
```

## Audio tools

Install FFmpeg with an MP3 encoder for volume adjustment. `ffprobe`, included in the FFmpeg package below, measures downloaded audio and is required when a feed omits duration.

```sh
sudo apt install ffmpeg  # Debian / Raspberry Pi OS
```

Continue with the [quick start](index.md), or read the [migration guide](migration.md) if you are upgrading from v3.
