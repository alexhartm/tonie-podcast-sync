"""Public v4 API."""

from .config import SettingsError, parse_settings
from .content import SyncedChapter, TonieContent, read_content
from .diagnostics import ErrorInfo
from .domain import Episode, EpisodeSorting, PodcastSource, SelectionPolicy, SyncJob, SyncMode, SyncPlan, TonieSnapshot
from .feeds import FeedSnapshot
from .results import RunReport, Status, SyncResult
from .state import read_status
from .sync import TonieSync

__all__ = [
    "Episode",
    "EpisodeSorting",
    "ErrorInfo",
    "FeedSnapshot",
    "PodcastSource",
    "RunReport",
    "SelectionPolicy",
    "SettingsError",
    "Status",
    "SyncJob",
    "SyncMode",
    "SyncPlan",
    "SyncResult",
    "SyncedChapter",
    "TonieContent",
    "TonieSnapshot",
    "TonieSync",
    "parse_settings",
    "read_content",
    "read_status",
]
