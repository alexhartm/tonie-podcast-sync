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
            settings.update(_parse(path.read_text(encoding="utf-8")))
    for key, value in os.environ.items():
        if key.startswith("TPS_CREATIVE_TONIES__"):
            target, option = key.removeprefix("TPS_CREATIVE_TONIES__").split("__")
            try:
                parsed = tomllib.loads(f"value={value}")["value"]
            except ValueError:
                parsed = value
            targets = _table(settings.setdefault("creative_tonies", {}), "creative_tonies")
            _table(targets.setdefault(target, {}), f"creative_tonies.{_field(target)}")[option.lower()] = parsed
    return settings


def credentials(settings: dict) -> tuple[str, str]:
    stored = _access(settings)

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


class SettingsError(ConfigError):
    """A validation failure without the input value or TOML source."""

    def __init__(self, code: str, path: str, message: str, *, line: int | None = None, column: int | None = None):
        self.code, self.path = code, path
        self.line, self.column = line, column
        location = f"{path}:{line}:{column}" if line and column else path
        super().__init__(f"{location}: {message}")

    def as_dict(self):
        return {"code": self.code, "path": self.path, "line": self.line, "column": self.column}


def _parse(text: str) -> dict:
    try:
        return {key.lower(): value for key, value in tomllib.loads(text).items()}
    except tomllib.TOMLDecodeError as exc:
        raise SettingsError(
            "INVALID_TOML",
            "settings",
            "Invalid TOML syntax.",
            line=getattr(exc, "lineno", None),
            column=getattr(exc, "colno", None),
        ) from None
    except (ValueError, RecursionError):
        raise SettingsError("INVALID_TOML", "settings", "Invalid TOML document.") from None


def parse_settings(text: str) -> list[SyncJob]:
    """Validate a standalone TOML draft without loading files or environment overrides."""
    return jobs(_parse(text))


def _table(value, path: str) -> dict:
    if not isinstance(value, dict):
        raise SettingsError("INVALID_TYPE", path, "Expected a table.")
    return value


def _access(settings: dict) -> dict:
    path = "tonie_cloud_access"
    access = {k.lower(): v for k, v in _table(settings.get(path, {}), path).items()}
    for key in ("username", "password"):
        if key in access and not isinstance(access[key], str):
            raise SettingsError("INVALID_TYPE", f"{path}.{key}", "Expected a string.")
    return access


def _field(key: str) -> str:
    # Quoted TOML keys can contain URLs or control characters.
    return key if key and all(c.isalnum() or c in "_-" for c in key) else "<key>"


def _check(cfg: dict, keys: set[str], path: str):
    for key in cfg:
        if key in keys:
            continue
        match = get_close_matches(key, keys, n=1)
        hint = f" Did you mean {match[0]}?" if match else ""
        raise SettingsError("UNKNOWN_OPTION", f"{path}.{_field(key)}", f"Unknown option.{hint}")


def _integer(cfg: dict, key: str, default: int, path: str) -> int:
    value = cfg.get(key, default)
    if type(value) is not int:
        raise SettingsError("INVALID_TYPE", f"{path}.{key}", "Expected an integer.")
    return value


def _minutes(cfg: dict, path: str) -> int:
    value = _integer(cfg, "maximum_length", 90, path)
    if not 1 <= value <= 90:
        raise SettingsError("OUT_OF_RANGE", f"{path}.maximum_length", "Expected 1 to 90 minutes.")
    return value


def _titles(cfg: dict, key: str, path: str) -> tuple[str, ...]:
    values = cfg.get(key, ())
    if not isinstance(values, list | tuple):
        raise SettingsError("INVALID_TYPE", f"{path}.{key}", "Expected a list of titles.")
    for i, title in enumerate(values):
        if not isinstance(title, str) or not title.strip():
            raise SettingsError("INVALID_VALUE", f"{path}.{key}[{i}]", "Expected a non-empty title.")
    return tuple(values)


def _source(cfg: dict, path: str) -> PodcastSource:
    _check(cfg, SOURCE_KEYS, path)
    if "podcast" not in cfg:
        raise SettingsError("MISSING_FIELD", f"{path}.podcast", "Specify a podcast feed.")
    url = cfg["podcast"]
    if not isinstance(url, str):
        raise SettingsError("INVALID_TYPE", f"{path}.podcast", "Expected a string.")
    if not url.strip():
        raise SettingsError("INVALID_VALUE", f"{path}.podcast", "Expected a non-empty feed URL or path.")
    try:
        sorting = EpisodeSorting(cfg.get("episode_sorting", EpisodeSorting.BY_DATE_NEWEST_FIRST))
    except ValueError:
        options = ", ".join(EpisodeSorting)
        raise SettingsError("INVALID_VALUE", f"{path}.episode_sorting", f"Expected one of: {options}.") from None
    minimum = _integer(cfg, "episode_min_duration_sec", 0, path)
    maximum = _integer(cfg, "episode_max_duration_sec", 5400, path)
    if minimum < 0:
        raise SettingsError("OUT_OF_RANGE", f"{path}.episode_min_duration_sec", "Expected zero or more seconds.")
    if maximum < minimum:
        raise SettingsError(
            "OUT_OF_RANGE", f"{path}.episode_max_duration_sec", "Must be at least the minimum duration."
        )
    policy = SelectionPolicy(
        sorting,
        minimum,
        maximum,
        _titles(cfg, "excluded_title_strings", path),
        _titles(cfg, "pinned_episode_names", path),
        _titles(cfg, "included_title_strings", path),
    )
    return PodcastSource(url, _minutes(cfg, path), policy)


def jobs(settings: dict, only: str = "") -> list[SyncJob]:
    _check(settings, {"creative_tonies", "tonie_cloud_access"}, "settings")
    _check(_access(settings), {"username", "password"}, "tonie_cloud_access")
    targets = _table(settings.get("creative_tonies", {}), "creative_tonies")
    if not targets:
        raise SettingsError("MISSING_FIELD", "creative_tonies", "Configure at least one Creative Tonie.")
    result = []
    for key, raw in targets.items():
        path = f"creative_tonies.{_field(key)}"
        if not key.strip():
            raise SettingsError("INVALID_VALUE", "creative_tonies", "Expected a non-empty Tonie ID.")
        cfg = {k.lower(): v for k, v in _table(raw, path).items()}
        _check(
            cfg,
            {"name", "wipe", "volume_adjustment", "maximum_length"}
            | ({"sources"} if "sources" in cfg else SOURCE_KEYS),
            path,
        )
        if not isinstance(cfg.get("name", ""), str):
            raise SettingsError("INVALID_TYPE", f"{path}.name", "Expected a string.")
        wipe = cfg.get("wipe", True)
        if not isinstance(wipe, bool):
            raise SettingsError("INVALID_TYPE", f"{path}.wipe", "Expected a boolean.")
        mode = SyncMode.REPLACE if wipe else SyncMode.APPEND
        volume = _integer(cfg, "volume_adjustment", 0, path)
        if "sources" in cfg:
            if not isinstance(cfg["sources"], list | tuple):
                raise SettingsError("INVALID_TYPE", f"{path}.sources", "Expected a list of sources.")
            if not cfg["sources"]:
                raise SettingsError("INVALID_VALUE", f"{path}.sources", "Specify at least one source.")
            sources = []
            seen = set()
            for i, entry in enumerate(cfg["sources"]):
                location = f"{path}.sources[{i}]"
                source = _source(_table(entry, location), location)
                if source.url in seen:
                    raise SettingsError("INVALID_VALUE", f"{location}.podcast", "Duplicate podcast source.")
                seen.add(source.url)
                sources.append(source)
            result.append(
                SyncJob(key, max_minutes=_minutes(cfg, path), mode=mode, volume_db=volume, sources=tuple(sources))
            )
        else:
            source = _source({k: v for k, v in cfg.items() if k in SOURCE_KEYS}, path)
            result.append(SyncJob(key, source.url, source.max_minutes, source.selection, mode, volume))
        if only and only not in (key, cfg.get("name")):
            result.pop()
    if not result or (only and len(result) != 1):
        raise ValueError("No matching or ambiguous target")
    return result
