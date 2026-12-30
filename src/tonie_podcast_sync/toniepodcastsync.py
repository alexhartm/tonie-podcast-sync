"""Compatibility facade for applications using the v3 API."""

import os

from rich.console import Console
from rich.table import Table

from .container_detection import is_running_in_container
from .domain import EpisodeSorting as EpisodeSorting
from .domain import SyncJob, SyncMode
from .podcast import Podcast
from .sync import TonieSync


def make_console() -> Console:
    override = os.getenv("TPS_SOFT_WRAP")
    return Console(soft_wrap=override.lower() != "false" if override is not None else not is_running_in_container())


def __getattr__(name: str):
    if name == "console":
        return make_console()
    raise AttributeError(name)


def overview(tonies):
    table = Table("ID", "Name", "Updated", "Household", "First episode")
    for t in tonies:
        table.add_row(t.id, t.name, t.updated or "-", t.household_name, t.chapters[0].title if t.chapters else "-")
    make_console().print(table)


class ToniePodcastSync(TonieSync):
    def __init__(self, user: str, pwd: str):
        super().__init__(user, pwd)

    def get_tonies(self):
        return list(self.inspect().values())

    def print_tonies_overview(self):
        overview(self.get_tonies())

    def sync_podcast_to_tonie(
        self,
        podcast: Podcast,
        tonie_id: str,
        max_minutes: int = 90,
        wipe: bool = True,
        *,
        maximum_length: int | None = None,
    ) -> bool:
        job = SyncJob(
            tonie_id,
            podcast.url,
            maximum_length if maximum_length is not None else max_minutes,
            podcast.policy,
            SyncMode.REPLACE if wipe else SyncMode.APPEND,
            podcast.volume_adjustment,
        )
        return self.sync([job], feeds={podcast.url: podcast.snapshot}).exit_code == 0
