"""Typer CLI interface for ripper."""

import logging
import shutil
import tomllib
from collections.abc import Callable
from pathlib import Path
from typing import TYPE_CHECKING, Annotated

import typer
from pydantic import ValidationError

from ripper.config.settings import Settings
from ripper.core.disc import DiscInfo
from ripper.core.makemkv import MakeMKVError
from ripper.core.ripper import RipCancelledError
from ripper.utils.formatting import sanitize_filename

if TYPE_CHECKING:
    from ripper.tui.jobs import RipJob

app = typer.Typer(
    name="rip",
    help="4K Blu-ray Ripper for Emby media servers.",
    no_args_is_help=False,
)

logger = logging.getLogger(__name__)

# Separate from interactive mode's, which may hold a backup the user kept
_CLI_BACKUP_DIR = ".pipeline-backup"

BackupOption = Annotated[
    Path | None,
    typer.Option(
        "--backup",
        "-b",
        exists=True,
        file_okay=False,
        dir_okay=True,
        resolve_path=True,
        help="Path to existing BDMV backup (skips the disc entirely).",
    ),
]
VerboseOption = Annotated[
    bool, typer.Option("--verbose", "-v", help="Show debug output.")
]


def _get_settings() -> Settings:
    """Load settings, exiting if the config is broken.

    Falling back to defaults would rip to the wrong place.
    """
    try:
        return Settings()
    except (ValidationError, tomllib.TOMLDecodeError, OSError) as exc:
        typer.echo(f"Bad config ({Settings.CONFIG_PATH}): {exc}", err=True)
        raise typer.Exit(2) from exc


def _configure_logging(verbose: bool) -> None:
    """Log warnings only, to keep progress display clean, unless verbose."""
    logging.basicConfig(format="%(levelname)s: %(message)s")
    logging.getLogger().setLevel(logging.DEBUG if verbose else logging.WARNING)


def _safe_name(name: str) -> str:
    """Make a movie or show name safe to use as a folder name."""
    safe = sanitize_filename(name)
    if not safe:
        raise typer.BadParameter(f"Not usable as a folder name: {name!r}")
    return safe


@app.callback(invoke_without_command=True)
def main(
    ctx: typer.Context, backup: BackupOption = None, verbose: VerboseOption = False
) -> None:
    """Launch interactive mode if no subcommand given."""
    _configure_logging(verbose)
    if ctx.invoked_subcommand is not None:
        return

    from ripper.tui.app import run_interactive

    run_interactive(_get_settings(), external_backup=backup, verbose=verbose)


def _rip(
    name: str,
    backup: Path | None,
    plan: "Callable[[Settings, DiscInfo], RipJob | None]",
) -> None:
    """Back up the disc, plan the rip, and run it."""
    from ripper.notifications import create_dispatcher
    from ripper.tui.flows import report_outcome, run_job
    from ripper.tui.prepare import create_backup, load_backup

    settings = _get_settings()
    dispatcher = create_dispatcher(settings)
    backup_root = settings.staging_dir / _CLI_BACKUP_DIR
    backup_dir = backup
    try:
        with report_outcome(dispatcher, name, ""):
            if backup_dir is None:
                backup_dir = create_backup(settings, backup_root)
            disc_info = load_backup(settings, backup_dir)
            job = plan(settings, disc_info)
            if job is not None:
                run_job(settings, disc_info, job, backup_dir, dispatcher)
    except (RipCancelledError, KeyboardInterrupt) as exc:
        typer.echo("\nCancelled by user.", err=True)
        raise typer.Exit(1) from exc
    except (MakeMKVError, OSError, ValueError) as exc:
        logger.debug("Rip failed", exc_info=True)
        typer.echo(f"\nError: {exc}", err=True)
        if backup is None and backup_dir is not None:
            typer.echo(f"Retry without the disc: --backup '{backup_dir}'", err=True)
        raise typer.Exit(1) from exc
    finally:
        dispatcher.flush()
    if backup is None:
        shutil.rmtree(backup_root)


@app.command()
def movie(
    name: Annotated[
        str, typer.Argument(help="Movie name with year, e.g. 'Dune (2021)'")
    ],
    no_extras: Annotated[
        bool, typer.Option("--no-extras", help="Rip main feature only")
    ] = False,
    backup: BackupOption = None,
) -> None:
    """Rip a single-disc movie."""
    from ripper.tui.jobs import plan_main_feature, plan_movie

    safe_name = _safe_name(name)
    plan = plan_main_feature if no_extras else plan_movie
    _rip(safe_name, backup, lambda _, disc_info: plan(disc_info, safe_name))


@app.command()
def multi(
    name: Annotated[str, typer.Argument(help="Movie name with year")],
    discs: Annotated[
        int, typer.Option("--discs", "-d", min=2, help="Number of discs")
    ] = 2,
    no_merge: Annotated[
        bool,
        typer.Option("--no-merge", help="Keep parts separate instead of merging"),
    ] = False,
    backup: BackupOption = None,
) -> None:
    """Rip a multi-disc movie. --backup applies to disc 1."""
    from ripper.tui.jobs import plan_multi_disc

    safe_name = _safe_name(name)
    _rip(
        safe_name,
        backup,
        lambda _, disc_info: plan_multi_disc(
            disc_info, safe_name, discs, merge=not no_merge
        ),
    )


@app.command()
def tv(
    show: Annotated[str, typer.Argument(help="TV show name, e.g. 'Seinfeld'")],
    season: Annotated[int, typer.Argument(min=0, help="Season number")],
    first_episode: Annotated[
        int | None,
        typer.Option(
            "--first-episode",
            "-e",
            min=1,
            help="First episode on this disc (default: next one not in the library).",
        ),
    ] = None,
    backup: BackupOption = None,
) -> None:
    """Rip a TV disc and organize episodes."""
    from ripper.tui.jobs import plan_tv

    safe_name = _safe_name(show)
    _rip(
        safe_name,
        backup,
        lambda settings, disc_info: plan_tv(
            settings,
            disc_info,
            safe_name,
            season,
            first_episode=lambda suggested: first_episode or suggested,
        ),
    )


@app.command()
def info(backup: BackupOption = None) -> None:
    """Show disc title info without ripping."""
    from ripper.tui.app import print_disc_summary
    from ripper.tui.display import print_title_table
    from ripper.tui.prepare import scan_and_classify

    try:
        disc = scan_and_classify(_get_settings(), backup)
    except MakeMKVError as exc:
        typer.echo(f"Error: {exc}", err=True)
        raise typer.Exit(1) from exc
    print_disc_summary(disc)
    print_title_table(disc, show_source=True)


@app.command()
def organize(
    staging: Path | None = typer.Option(
        None,
        "--staging",
        "-s",
        file_okay=False,
        dir_okay=True,
        resolve_path=True,
        help="Staging root to process (defaults to configured staging_dir).",
    ),
) -> None:
    """Re-organize existing rip folders from staging into libraries."""
    settings = _get_settings()
    root = staging or settings.staging_dir

    from ripper.core.organizer import reorganize_staging
    from ripper.integrations.emby import refresh_library

    result = reorganize_staging(settings, staging_root=root)

    typer.echo(f"Staging root: {root}")
    typer.echo(
        "Processed: "
        f"movies={len(result.movies)}, "
        f"tv={len(result.tv)}, "
        f"multi-disc={len(result.multi_disc)}"
    )
    if result.processed_count and refresh_library(settings):
        typer.echo("Emby library scan started.")
    if result.skipped:
        typer.echo(f"Skipped: {len(result.skipped)} directory(s)")
    if result.errors:
        typer.echo(f"Errors: {len(result.errors)}", err=True)
        for source, error in result.errors:
            typer.echo(f"  {source}: {error}", err=True)
        raise typer.Exit(1)
    if result.processed_count == 0:
        typer.echo("Nothing to organize.")
    else:
        typer.echo("Organize pass complete.")


@app.command("debug-progress")
def debug_progress(
    trace: Path = typer.Argument(
        ...,
        exists=True,
        dir_okay=False,
        file_okay=True,
        resolve_path=True,
        help=("Path to a JSONL trace generated with RIPPER_PROGRESS_DEBUG=1"),
    ),
    tail: int = typer.Option(
        10,
        "--tail",
        min=1,
        max=100,
        help="Number of tail lines to include in diagnostics.",
    ),
    show_raw: bool = typer.Option(
        False,
        "--show-raw",
        help="Show tail of raw makemkv lines as captured.",
    ),
) -> None:
    """Summarize a progress debug trace."""
    from ripper.core.progress_debug import summarize_progress_trace

    summary = summarize_progress_trace(trace, tail_size=tail)
    typer.echo(f"Trace: {trace}")
    typer.echo(f"Raw lines: {summary.raw_lines}")
    typer.echo(f"Progress updates: {summary.progress_updates}")
    typer.echo(f"Malformed lines: {summary.malformed_lines}")
    typer.echo(f"Process exit code: {summary.exit_code}")
    typer.echo(f"Final progress: {summary.final_progress}")
    if show_raw:
        typer.echo(f"\nRaw line tail ({len(summary.raw_tail)}):")
        for line in summary.raw_tail:
            typer.echo(f"  {line}")


@app.command()
def batch(verbose: VerboseOption = False) -> None:
    """Batch-rip multiple discs with overlapping backup and remux."""
    from ripper.tui.batch import run_batch

    if verbose:
        _configure_logging(verbose)
    run_batch(_get_settings(), verbose=verbose)


@app.command()
def eject() -> None:
    """Eject the disc."""
    settings = _get_settings()
    from ripper.utils.drive import eject_disc

    if eject_disc(settings.device):
        typer.echo("Disc ejected")
    else:
        typer.echo("Eject failed", err=True)
        raise typer.Exit(1)
