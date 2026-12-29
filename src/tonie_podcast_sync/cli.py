"""Interactive setup, preview, synchronization and read-only inventory."""

import json
import os
import platform
import shutil
import time
from contextlib import contextmanager, nullcontext
from datetime import datetime
from importlib.metadata import version
from pathlib import Path

import tomli_w
import typer
from rich.prompt import Confirm, IntPrompt, Prompt
from rich.table import Table

from . import config
from .cloud import CloudError
from .content import cached
from .domain import EpisodeSorting
from .results import describe
from .state import State, atomic_write
from .sync import TonieSync
from .toniepodcastsync import make_console, overview

app = typer.Typer(no_args_is_help=True, pretty_exceptions_enable=False)


def configured_client(settings: dict, state_dir: Path | None) -> TonieSync:
    return TonieSync(*config.credentials(settings), state_dir=state_dir or config.directory() / "state")


@app.callback(invoke_without_command=True)
def root(show_version: bool = typer.Option(False, "--version")):
    if show_version:
        typer.echo(version("tonie-podcast-sync"))
        raise typer.Exit()


@contextmanager
def errors(as_json: bool = False):
    def fail(code, detail, status):
        if as_json:
            typer.echo(json.dumps({"schema": 1, "error": code, "detail": detail, "exit_code": status}))
        else:
            typer.echo(f"{code}: {detail}", err=True)
        raise typer.Exit(status) from None

    try:
        yield
    except typer.Exit:
        raise
    except CloudError as exc:
        hint = "Run tps init or set TPS_TONIE_CLOUD_ACCESS__USERNAME and TPS_TONIE_CLOUD_ACCESS__PASSWORD."
        fail(exc.code, hint if exc.code == "MISSING_CREDENTIALS" else "Check Cloud availability and access.", 1)
    except config.ConfigError as exc:
        fail("INVALID_SETTINGS", str(exc), 2)
    except (ValueError, KeyError, TypeError, AttributeError) as exc:
        fail("INVALID_SETTINGS", f"Check settings.toml or run tps init ({type(exc).__name__}).", 2)
    except (OSError, RuntimeError) as exc:
        fail("OPERATION_FAILED", type(exc).__name__, 1)


@app.command("update-tonies", hidden=True)
@app.command()
def sync(
    dry_run: bool = typer.Option(False, "--dry-run", help="Preview without audio transfers or cloud changes."),
    tonie: str = typer.Option("", "--tonie", help="Configured ID or unique name."),
    as_json: bool = typer.Option(False, "--json"),
    report_file: Path | None = typer.Option(None, "--report-file"),
    state_dir: Path | None = typer.Option(None, "--state-dir"),
    verbose: bool = typer.Option(False, "--verbose"),
    no_progress: bool = typer.Option(False, "--no-progress"),
):
    """Update configured Tonies and verify Cloud chapters."""
    with errors(as_json):
        settings = config.load()
        jobs = config.jobs(settings, tonie)
        console = make_console()
        progress = console.is_terminal and not no_progress and not as_json
        with (
            configured_client(settings, state_dir) as client,
            console.status("Synchronizing…") if progress else nullcontext(),
        ):
            report = client.sync(jobs, dry_run=dry_run)
        report_failed = False
        if report_file:
            try:
                report.write_json(report_file)
            except OSError:
                report_failed = True
                typer.echo("Could not save report file.", err=True)
        if as_json:
            data = report.as_dict()
            if report_failed:
                data.update(exit_code=1, local_errors=["save_report"])
            typer.echo(json.dumps(data, ensure_ascii=False))
        else:
            for result in report.results:
                name = result.snapshot.name if result.snapshot else result.tonie_id
                if result.error:
                    reason = "" if result.reason == f"HTTP_{result.error.http_status}" else f" ({result.reason})"
                    console.print(f"{name}: {result.status.value}{reason} · {result.error}", markup=False)
                else:
                    console.print(f"{name}: {result.status.value} {result.reason}", markup=False)
                if result.local_errors:
                    console.print(f"  Local write failed: {', '.join(result.local_errors)}", markup=False)
                if verbose and result.plan:
                    console.print(
                        f"  Planned: {len(result.plan.entries)} chapters · {result.planned_seconds}s · "
                        f"{result.uploads} uploaded · {result.reused_chapters} reused"
                    )
                    console.print(f"  Existing: {sum(c.seconds for c in result.plan.target.chapters):.0f}s")
                if result.plan and (verbose or dry_run):
                    for entry in result.plan.entries:
                        console.print(
                            f"  {'keep' if entry.chapter else 'add'} {entry.title} ({entry.seconds}s)", markup=False
                        )
            console.print(f"{len(jobs)} targets · {report.uploads} uploads · {report.cloud_requests} cloud requests")
        raise typer.Exit(1 if report_failed else report.exit_code)


@app.command("list-tonies", hidden=True)
@app.command("list")
@app.command("inspect")
def inspect_tonies(as_json: bool = typer.Option(False, "--json")):
    """Read Cloud chapters without fetching feeds or writing to the Cloud."""
    with errors(as_json), TonieSync(*config.credentials(config.load())) as client:
        inventory = client.inspect()
        targets = inventory.values()
        if inventory.failures or inventory.unavailable_households:
            raise CloudError("INCOMPLETE_INVENTORY")
        if as_json:
            typer.echo(json.dumps([describe(t) for t in targets]))
        else:
            overview(targets)


def check_settings(as_json: bool, *, diagnostics: bool):
    with errors(as_json):
        settings = config.load()
        jobs = config.jobs(settings)
        credentials = all(config.credentials(settings))
        tools = {name: shutil.which(name) for name in ("ffmpeg", "ffprobe")}
        result: dict = {"jobs": len(jobs), **{name: bool(path) for name, path in tools.items()}}
        if diagnostics:
            directory = config.directory()
            state = directory / "state"
            writable = os.access(state if state.exists() else directory, os.W_OK | os.X_OK)
            result.update(
                version=version("tonie-podcast-sync"),
                python=platform.python_version(),
                configuration=str(directory),
                credentials=credentials,
                state_writable=writable,
            )
            if not as_json:
                typer.echo(f"tonie-podcast-sync {result['version']} · Python {result['python']}")
                typer.echo(f"Configuration: {directory}")
                if not os.getenv("TPS_CONFIG_DIR") and directory == Path.home() / ".toniepodcastsync":
                    typer.echo(
                        f"Legacy location. To migrate, move the entire directory to {config.default_directory()}."
                    )
                typer.echo(f"Credentials: {'configured' if credentials else 'missing'}")
                typer.echo(f"State: {state} ({'writable' if writable else 'not writable'})")
                for name, path in tools.items():
                    typer.echo(f"{name}: {path or 'unavailable'}")
        if not credentials:
            raise CloudError("MISSING_CREDENTIALS")
        if any(j.volume_db for j in jobs) and not tools["ffmpeg"]:
            raise config.ConfigError("Install FFmpeg or disable volume adjustment.")
        typer.echo(json.dumps(result) if as_json else f"{len(jobs)} valid jobs")


@app.command()
def validate(as_json: bool = typer.Option(False, "--json")):
    """Check configuration offline."""
    check_settings(as_json, diagnostics=False)


@app.command()
def doctor(as_json: bool = typer.Option(False, "--json")):
    """Show local prerequisites and configuration status."""
    check_settings(as_json, diagnostics=True)


@app.command()
def status(state_dir: Path | None = None, as_json: bool = typer.Option(False, "--json")):
    """Inspect local journal entries without contacting the Cloud."""
    with errors(as_json):
        state = State(state_dir or config.directory() / "state")
        state.load()
        records = {
            k: {"pending": bool(v.get("pending")), "at": v.get("at", v.get("confirmed_at"))}
            for k, v in state.records.items()
            if isinstance(v, dict)
        }
        cooldown = state.records.get("cooldown")
        if as_json:
            typer.echo(json.dumps({"schema": 1, "targets": records, "cooldown": cooldown}))
            return
        if cooldown and cooldown > time.time():
            typer.echo(f"Cloud cooldown until {datetime.fromtimestamp(cooldown):%Y-%m-%d %H:%M}")
        if not records:
            typer.echo("No sync history.")
            return
        table = Table("Tonie", "Last journal entry", "Status")
        for key, record in records.items():
            item = cached(state.path.parent, key)
            at = record["at"]
            stamp = datetime.fromtimestamp(at).strftime("%Y-%m-%d %H:%M") if at else "-"
            label = "Pending" if record["pending"] else "Confirmed" if at else "Unknown"
            table.add_row(item.name if item else key, stamp, label)
        make_console().print(table)


@app.command()
def recover(
    tonie: str = typer.Option(..., "--tonie"),
    accept_current: bool = False,
    state_dir: Path | None = None,
    as_json: bool = typer.Option(False, "--json"),
):
    """Reconcile a pending write. --accept-current trusts the observed Cloud state."""
    with errors(as_json):
        settings = config.load()
        job = config.jobs(settings, tonie)[0]
        with configured_client(settings, state_dir) as client:
            result = client.recover(job.tonie_id, accept_current=accept_current)
        typer.echo(json.dumps(result.as_dict()) if as_json else result.reason)
        if result.local_errors and not as_json:
            typer.echo("Local journal write failed.", err=True)
        raise typer.Exit(int(not result.ok or bool(result.local_errors)))


@app.command("create-settings-file", hidden=True)
@app.command()
def init():
    """Configure podcasts interactively."""
    with errors():
        user, password = config.credentials(config.load())
        save = False
        if not user or not password or not Confirm.ask("Use existing credentials?"):
            user = Prompt.ask("Username")
            password = Prompt.ask("Password", password=True)
            save = Confirm.ask("Save credentials locally in .secrets.toml?")
        with TonieSync(user, password) as client:
            targets = client.inspect()
        jobs = {}
        for key, target in targets.items():
            url = Prompt.ask(f"{target.name} ({key}) — podcast URL or blank to skip", default="")
            if url:
                jobs[key] = {
                    "podcast": url,
                    "name": target.name,
                    "episode_sorting": Prompt.ask(
                        "Order",
                        choices=[e.value for e in EpisodeSorting],
                        default=EpisodeSorting.BY_DATE_NEWEST_FIRST.value,
                    ),
                    "maximum_length": IntPrompt.ask("Total minutes", default=90),
                    "episode_min_duration_sec": IntPrompt.ask("Minimum episode seconds", default=0),
                    "episode_max_duration_sec": IntPrompt.ask("Maximum episode seconds", default=5400),
                    "volume_adjustment": IntPrompt.ask("Volume change in dB", default=0),
                    "wipe": Confirm.ask("Replace existing content? No appends new episodes.", default=True),
                }
        data = {"creative_tonies": jobs}
        config.jobs(data)
        path = config.directory() / "settings.toml"
        if path.exists() and not Confirm.ask("Replace existing settings?", default=False):
            return
        if save:
            secret = {"tonie_cloud_access": {"username": user, "password": password}}
            atomic_write(path.with_name(".secrets.toml"), tomli_w.dumps(secret).encode())
        atomic_write(path, tomli_w.dumps(data).encode())
        typer.echo(f"Saved {path}. Preview with tps sync --dry-run.")
