"""Interactive rip of a single disc."""

from __future__ import annotations

import logging
import shutil
from typing import TYPE_CHECKING

from rich.panel import Panel
from rich.table import Table

from ripper.core.disc import DiscInfo, MediaType
from ripper.core.makemkv import MakeMKVError
from ripper.core.ripper import RipCancelledError, backup_is_valid
from ripper.metadata.matcher import clean_disc_name
from ripper.notifications import EventType, NotificationEvent, create_dispatcher
from ripper.tui.display import console, print_title_table
from ripper.tui.flows import report_outcome, run_job
from ripper.tui.prepare import (
    backup_path,
    create_backup,
    load_backup,
    scan_and_classify,
)
from ripper.tui.prompts import ask_yes_no, choose_job

if TYPE_CHECKING:
    from pathlib import Path

    from ripper.config.settings import Settings
    from ripper.notifications import NotificationDispatcher

logger = logging.getLogger(__name__)

_MEDIA_LABELS = {
    MediaType.MOVIE: "Movie",
    MediaType.TV_SHOW: "TV Show",
    MediaType.UNKNOWN: "Unknown",
}


def run_interactive(
    settings: Settings,
    external_backup: Path | None = None,
    verbose: bool = False,
) -> None:
    """Back up the disc, then offer a menu of ways to rip it.

    Args:
        settings: App settings.
        external_backup: Existing backup to use instead of the drive. It is
            never deleted.
        verbose: Show source files in the title table.
    """
    console.print()
    dispatcher = create_dispatcher(settings)
    try:
        backup_dir = external_backup or _reuse_or_create_backup(settings)
        disc_info = load_backup(settings, backup_dir)
    except (MakeMKVError, OSError) as exc:
        logger.debug("Preparing disc failed", exc_info=True)
        console.print(f"  [red]{exc}[/]")
        return

    print_disc_summary(disc_info)
    print_title_table(disc_info, show_source=verbose)
    _menu_loop(settings, disc_info, backup_dir, dispatcher)

    # Ctrl+C skips this, leaving the backup for the next run.
    if external_backup is None and ask_yes_no("Delete backup?", default=False):
        shutil.rmtree(backup_dir)
        console.print("  [dim]Backup removed.[/]")
    dispatcher.flush()


def _reuse_or_create_backup(settings: Settings) -> Path:
    existing = backup_path(settings.staging_dir)
    if backup_is_valid(existing) and ask_yes_no(
        "Previous backup found. Reuse it?", default=True
    ):
        return existing
    # Confirm the disc reads, and show what it is, before the long part.
    print_disc_summary(scan_and_classify(settings))
    return create_backup(settings, settings.staging_dir)


def _menu_loop(
    settings: Settings,
    disc_info: DiscInfo,
    backup_dir: Path,
    dispatcher: NotificationDispatcher,
) -> None:
    """Rip as many times as the user likes from one backup."""
    while True:
        dispatcher.notify(
            NotificationEvent(
                EventType.ACTION_NEEDED, "Ready: choose a rip mode", disc_info.name
            )
        )
        job = choose_job(settings, disc_info)
        if job is None:
            return
        try:
            with report_outcome(dispatcher, job.name, disc_info.name):
                run_job(settings, disc_info, job, backup_dir, dispatcher)
        except (RipCancelledError, KeyboardInterrupt):
            console.print("\n  [yellow]Cancelled.[/]")
        except (MakeMKVError, OSError) as exc:
            logger.debug("Rip failed", exc_info=True)
            console.print(f"\n  [red]Error: {exc}[/]")


def print_disc_summary(disc_info: DiscInfo) -> None:
    """Print a panel saying what is on a disc."""
    name = disc_info.title or clean_disc_name(disc_info.name)
    main_count = len(disc_info.main_titles)
    summary = Table.grid(padding=(0, 1))
    summary.add_column(style="cyan", justify="right")
    summary.add_column()
    summary.add_row("Disc", f"[dim]{disc_info.name}[/]")
    summary.add_row(
        "Detected", f"[bold]{name}[/] ({_MEDIA_LABELS[disc_info.media_type]})"
    )
    summary.add_row(
        "Titles",
        f"{len(disc_info.titles)} total ({main_count} main, "
        f"{len(disc_info.extra_titles)} extras)",
    )
    console.print(Panel.fit(summary, border_style="cyan"))
    console.print()
