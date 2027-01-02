"""Carry out a planned rip: remux, organize, and tell Emby."""

from __future__ import annotations

import logging
import shutil
from contextlib import contextmanager
from typing import TYPE_CHECKING

from ripper.core.disc import DiscInfo, ExtraType, Title
from ripper.core.makemkv import MakeMKVError
from ripper.core.organizer import (
    MovieFiles,
    organize_movie,
    organize_multi_disc,
    organize_tv,
)
from ripper.core.ripper import RipCancelledError, remux_from_backup
from ripper.integrations.emby import refresh_library
from ripper.metadata.classifier import classify_extra
from ripper.notifications import EventType, NotificationEvent
from ripper.tui.display import classify_extras_interactive, console, print_progress
from ripper.tui.jobs import RipJob, RipMode, check_destination, movie_titles
from ripper.tui.prepare import create_backup, load_backup
from ripper.utils.drive import eject_disc, wait_for_disc
from ripper.utils.matching import find_title_for_mkv

if TYPE_CHECKING:
    from collections.abc import Iterator
    from pathlib import Path

    from ripper.config.settings import Settings
    from ripper.core.progress import ProgressCallback
    from ripper.notifications import NotificationDispatcher

logger = logging.getLogger(__name__)

_DISC_WAIT_SECONDS = 120


def run_job(
    settings: Settings,
    disc_info: DiscInfo,
    job: RipJob,
    backup_dir: Path,
    dispatcher: NotificationDispatcher,
) -> None:
    """Rip and organize a disc that has been backed up."""
    check_destination(settings, job)
    if job.mode == RipMode.MULTI:
        _run_multi_disc(settings, disc_info, job, backup_dir, dispatcher)
    else:
        console.print(f"\n  [bold]Remuxing: {job.name}[/]")
        created = remux_job(settings, job, backup_dir, print_progress)
        console.print()
        organize_job(settings, disc_info, job, created, dispatcher)
    if settings.auto_eject:
        eject_disc(settings.device)


def remux_job(
    settings: Settings,
    job: RipJob,
    backup_dir: Path,
    on_progress: ProgressCallback,
) -> list[Path]:
    """Save a job's titles to its staging folder, returning the files."""
    return remux_from_backup(
        backup_dir, job.titles, job.staging_dir(settings), settings, on_progress
    )


def organize_job(
    settings: Settings,
    disc_info: DiscInfo,
    job: RipJob,
    created: list[Path],
    dispatcher: NotificationDispatcher,
) -> None:
    """Move a job's ripped files into the library."""
    staging = job.staging_dir(settings)
    if job.mode == RipMode.SELECT:
        console.print(f"  [green bold]Done![/] Files are in {staging}")
        console.print("  [dim]Run `rip organize` to move them into the library.[/]")
        return

    console.print("  Organizing files...")
    if job.mode == RipMode.TV:
        output = _organize_episodes(settings, disc_info, job, created)
    else:
        files = identify_movie_files(disc_info, created, dispatcher)
        output = organize_movie(staging, job.name, files, settings)
    _report_done(settings, output)


@contextmanager
def report_outcome(
    dispatcher: NotificationDispatcher, name: str, disc_name: str
) -> Iterator[None]:
    """Notify when a rip finishes or fails. Errors still propagate."""
    try:
        yield
    except RipCancelledError:
        raise
    except Exception:
        dispatcher.notify(
            NotificationEvent(EventType.RIP_FAILED, f"Rip failed: {name}", disc_name)
        )
        raise
    dispatcher.notify(
        NotificationEvent(EventType.RIP_COMPLETE, f"Rip complete: {name}", disc_name)
    )


def identify_movie_files(
    disc_info: DiscInfo,
    created: list[Path],
    dispatcher: NotificationDispatcher,
) -> MovieFiles:
    """Work out which ripped file is the movie and what the others are.

    Asks the user about extras TheDiscDB does not know.
    """
    titles = {mkv: find_title_for_mkv(mkv, disc_info.titles) for mkv in created}
    main = _find_main_file(disc_info, titles)

    files = MovieFiles(main=main)
    unknown: list[Path] = []
    for mkv, title in titles.items():
        if mkv == main:
            continue
        if title is None or title.discdb_info is None:
            unknown.append(mkv)
            continue
        files.names[mkv] = title.display_name
        if title.is_main_feature:
            files.versions.append(mkv)
        else:
            files.extras[mkv] = title.suggested_extra_type or ExtraType.EXTRAS

    if unknown:
        files.extras.update(classify_extras_interactive(unknown, disc_info, dispatcher))
    return files


def _find_main_file(disc_info: DiscInfo, titles: dict[Path, Title | None]) -> Path:
    """The file holding the main feature, or the largest if none was detected."""
    primary = disc_info.primary_main_title
    if primary is None:
        return max(titles, key=lambda mkv: mkv.stat().st_size)
    for mkv, title in titles.items():
        if title is primary:
            return mkv
    # Guessing here is how an extra ends up filed as the movie.
    raise MakeMKVError(
        f"Cannot tell which file is the main feature (title {primary.id}) "
        f"among: {', '.join(mkv.name for mkv in titles)}"
    )


def _organize_episodes(
    settings: Settings, disc_info: DiscInfo, job: RipJob, created: list[Path]
) -> Path:
    """Move episodes, and any extras ripped with them, into the TV library."""
    episode_map: dict[Path, int] = {}
    extras: dict[Path, ExtraType] = {}
    names: dict[Path, str] = {}
    for mkv in created:
        title = find_title_for_mkv(mkv, disc_info.titles)
        if title and title.id in job.episodes:
            episode_map[mkv] = job.episodes[title.id]
            continue
        suggested = title.suggested_extra_type if title else None
        extras[mkv] = suggested or classify_extra(mkv.stem)
        if title and title.discdb_info:
            names[mkv] = title.display_name
    if not episode_map:
        raise MakeMKVError(f"None of the episodes of {job.name} could be saved")
    return organize_tv(
        job.staging_dir(settings),
        job.name,
        job.season,
        episode_map,
        settings,
        extras=extras,
        names=names,
    )


def _run_multi_disc(
    settings: Settings,
    disc_info: DiscInfo,
    job: RipJob,
    backup_dir: Path,
    dispatcher: NotificationDispatcher,
) -> None:
    """Rip each disc of a multi-disc movie, then join them."""
    discs: list[MovieFiles] = []
    staging_dirs: list[Path] = []

    for number in range(1, job.disc_count + 1):
        staging = job.disc_staging_dir(settings, number)
        if number > 1:
            _wait_for_next_disc(settings, job, number, dispatcher)
            backup_dir = create_backup(settings, staging)
            disc_info = load_backup(settings, backup_dir)

        console.print(f"\n  [bold]Remuxing: disc {number}/{job.disc_count}[/]")
        created = remux_from_backup(
            backup_dir, movie_titles(disc_info), staging, settings, print_progress
        )
        console.print()
        # The caller owns disc 1's backup; the rest are ours to clean up.
        if number > 1:
            shutil.rmtree(backup_dir, ignore_errors=True)
        discs.append(identify_movie_files(disc_info, created, dispatcher))
        staging_dirs.append(staging)

    console.print("  Organizing and merging files...")
    output = organize_multi_disc(
        staging_dirs, discs, job.name, settings, merge=job.merge
    )
    _report_done(settings, output)


def _wait_for_next_disc(
    settings: Settings,
    job: RipJob,
    number: int,
    dispatcher: NotificationDispatcher,
) -> None:
    """Eject, then wait for the user to insert the given disc."""
    eject_disc(settings.device)
    dispatcher.notify(
        NotificationEvent(
            EventType.INSERT_DISC,
            f"Insert disc {number} of {job.disc_count}",
            job.name,
        )
    )
    while True:
        try:
            input(f"\n  Insert disc {number} and press Enter...")
        except EOFError as exc:
            raise RipCancelledError(f"No disc {number}") from exc
        console.print("  [dim]Waiting for disc...[/]")
        if wait_for_disc(settings.device, timeout_seconds=_DISC_WAIT_SECONDS):
            return
        console.print(f"  [red]Disc {number} not detected[/]")


def _report_done(settings: Settings, output: Path) -> None:
    console.print(f"  [green bold]Done![/] Output: {output}")
    if refresh_library(settings):
        console.print("  [dim]Emby library scan started[/]")
