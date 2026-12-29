"""Discover one configuration directory for settings, credentials and state."""

import os
import tomllib
from difflib import get_close_matches
from pathlib import Path

from .domain import EpisodeSorting, PodcastSource, SelectionPolicy, SyncJob, SyncMode


def default_directory() -> Path:
    root = Path(os.getenv("XDG_CONFIG_HOME", ""))
    if not root.is_absolute():
        root = Path.home() / ".config"
    return root / "tonie-podcast-sync"


def directory() -> Path:
    if override := os.getenv("TPS_CONFIG_DIR"):
        return Path(override).expanduser()
    preferred = default_directory()
    for candidate in (preferred, Path.home() / ".toniepodcastsync"):
        if (candidate / "settings.toml").exists():
            return candidate
    return preferred


def load() -> dict:
    settings = {}
    root = directory()
    for name in ("settings.toml", ".secrets.toml"):
        path = root / name
        if path.exists():
            settings.update({k.lower(): v for k, v in tomllib.loads(path.read_text(encoding="utf-8")).items()})
    for key, value in os.environ.items():
        if key.startswith("TPS_CREATIVE_TONIES__"):
            target, option = key.removeprefix("TPS_CREATIVE_TONIES__").split("__")
            try:
                parsed = tomllib.loads(f"value={value}")["value"]
            except ValueError:
                parsed = value
            settings.setdefault("creative_tonies", {}).setdefault(target, {})[option.lower()] = parsed
    return settings


def credentials(settings: dict) -> tuple[str, str]:
    stored = {k.lower(): v for k, v in settings.get("tonie_cloud_access", {}).items()}

    def get(field: str, short: str):
        return (
            os.getenv(f"TPS_TONIE_CLOUD_ACCESS__{field}")
            or os.getenv(f"TPS_TONIE_CLOUD_ACCESS_{field}")
            or os.getenv(f"TONIE_{field}")
            or os.getenv(short)
            or stored.get(field.lower(), "")
        )

    return get("USERNAME", "TONIE_USER"), get("PASSWORD", "TONIE_PWD")


SOURCE_KEYS = {
    "podcast",
    "maximum_length",
    "episode_sorting",
    "episode_min_duration_sec",
    "episode_max_duration_sec",
    "excluded_title_strings",
    "included_title_strings",
    "pinned_episode_names",
}


class ConfigError(ValueError):
    """Only field names and safe diagnostics may be displayed."""


def _check(cfg: dict, keys: set[str], path: str):
    for key in cfg.keys() - keys:
        match = get_close_matches(key, keys, n=1)
        hint = f" Did you mean {match[0]}?" if match else ""
        raise ConfigError(f"{path}.{key}: unknown option.{hint}")


def _source(cfg: dict, path: str) -> PodcastSource:
    _check(cfg, SOURCE_KEYS, path)
    try:
        policy = SelectionPolicy(
            EpisodeSorting(cfg.get("episode_sorting", "by_date_newest_first")),
            cfg.get("episode_min_duration_sec", 0),
            cfg.get("episode_max_duration_sec", 5400),
            cfg.get("excluded_title_strings", ()),
            cfg.get("pinned_episode_names", ()),
            cfg.get("included_title_strings", ()),
        )
        return PodcastSource(cfg["podcast"], cfg.get("maximum_length", 90), policy)
    except (ValueError, TypeError, KeyError) as exc:
        raise ConfigError(f"{path}: check podcast, sorting, durations and title lists") from exc


def jobs(settings: dict, only: str = "") -> list[SyncJob]:
    _check(settings, {"creative_tonies", "tonie_cloud_access"}, "settings")
    _check(
        {k.lower(): v for k, v in settings.get("tonie_cloud_access", {}).items()},
        {"username", "password"},
        "tonie_cloud_access",
    )
    result = []
    for key, raw in settings["creative_tonies"].items():
        cfg = {k.lower(): v for k, v in raw.items()}
        path = f"creative_tonies.{key}"
        _check(
            cfg,
            {"name", "wipe", "volume_adjustment", "maximum_length"}
            | ({"sources"} if "sources" in cfg else SOURCE_KEYS),
            path,
        )
        if not isinstance(cfg.get("name", ""), str):
            raise ConfigError(f"{path}.name must be a string")
        wipe = cfg.get("wipe", True)
        if not isinstance(wipe, bool):
            raise ConfigError(f"{path}.wipe must be a boolean")
        mode = SyncMode.REPLACE if wipe else SyncMode.APPEND
        volume = cfg.get("volume_adjustment", 0)
        if type(volume) is not int:
            raise ConfigError(f"{path}.volume_adjustment must be an integer")
        if "sources" in cfg:
            sources = tuple(_source(s, f"{path}.sources[{i}]") for i, s in enumerate(cfg["sources"]))
            result.append(
                SyncJob(key, max_minutes=cfg.get("maximum_length", 90), mode=mode, volume_db=volume, sources=sources)
            )
        else:
            source = _source({k: v for k, v in cfg.items() if k in SOURCE_KEYS}, path)
            result.append(SyncJob(key, source.url, source.max_minutes, source.selection, mode, volume))
        if only and only not in (key, cfg.get("name")):
            result.pop()
    if not result or (only and len(result) != 1):
        raise ValueError("No matching or ambiguous target")
    return result
