"""Batch mode: back up one disc while the previous one is being remuxed."""

from __future__ import annotations

import logging
import shutil
from concurrent.futures import Future, ThreadPoolExecutor, wait
from dataclasses import dataclass
from pathlib import Path
from typing import TYPE_CHECKING, Final

from ripper.core.disc import DiscInfo
from ripper.core.makemkv import MakeMKVError
from ripper.core.ripper import RipCancelledError, cancel_all_rips
from ripper.notifications import EventType, NotificationEvent, create_dispatcher
from ripper.tui.app import print_disc_summary
from ripper.tui.display import ConcurrentProgress, console, print_title_table
from ripper.tui.flows import organize_job, remux_job, report_outcome, run_job
from ripper.tui.jobs import RipJob, RipMode, check_destination
from ripper.tui.prepare import create_backup, load_backup, scan_and_classify
from ripper.tui.prompts import ask, ask_yes_no, choose_job, show_menu
from ripper.utils.drive import eject_disc, wait_for_disc

if TYPE_CHECKING:
    from ripper.config.settings import Settings
    from ripper.core.progress import ProgressCallback, RipProgress

logger = logging.getLogger(__name__)

_DISC_WAIT_SECONDS: Final = 120
_BACKUP_PREFIX: Final = ".backup-disc"
_DONE_COMMANDS: Final = {"done", "d"}


@dataclass(frozen=True)
class _PendingRip:
    """A disc being remuxed in the background, to be organized afterwards."""

    remux: Future[list[Path]]
    disc_info: DiscInfo
    job: RipJob
    backup_root: Path


def run_batch(settings: Settings, verbose: bool = False) -> None:
    """Rip a stack of discs, overlapping each backup with the last remux."""
    _BatchSession(settings, verbose).run()


class _BatchSession:
    def __init__(self, settings: Settings, verbose: bool) -> None:
        self._settings = settings
        self._verbose = verbose
        self._dispatcher = create_dispatcher(settings)
        self._executor = ThreadPoolExecutor(max_workers=1)
        self._pending: _PendingRip | None = None
        self._finished_backups: list[Path] = []
        # Where background remux progress goes. None while the user is at a
        # prompt, which a progress line would overwrite.
        self._remux_display: ProgressCallback | None = None

    def run(self) -> None:
        console.print(
            "\n  [bold]Batch mode[/]: backup and remux overlap across discs\n"
        )
        self._mention_old_backups()
        more = True
        while more:
            try:
                self._process_disc()
                more = self._wait_for_next_disc()
            except KeyboardInterrupt:
                more = self._handle_interrupt()
        self._finish_last_disc()
        self._offer_backup_cleanup()
        self._executor.shutdown()
        self._dispatcher.flush()
        console.print("\n  [bold]Batch complete.[/]")

    def _process_disc(self) -> None:
        """Back up the disc in the drive, ask what to do, and start the remux."""
        backup_root = self._new_backup_root()
        try:
            print_disc_summary(scan_and_classify(self._settings))
            backup_dir = self._backup(backup_root)
            disc_info = load_backup(self._settings, backup_dir)
        except (MakeMKVError, OSError) as exc:
            logger.debug("Preparing disc failed", exc_info=True)
            console.print(f"  [red]Skipping disc: {exc}[/]")
            return

        # Organize the previous disc first: it may ask questions, and a TV
        # disc needs to see which episodes are already in the library.
        self._finish_pending()

        print_disc_summary(disc_info)
        print_title_table(disc_info, show_source=self._verbose)
        self._dispatcher.notify(
            NotificationEvent(
                EventType.ACTION_NEEDED, "Ready: choose a rip mode", disc_info.name
            )
        )
        job = self._choose_possible_job(disc_info)
        if job is None:
            console.print(f"  [dim]Disc skipped. Backup kept in {backup_dir}[/]")
        elif job.mode == RipMode.MULTI:
            self._run_multi_disc(disc_info, job, backup_root, backup_dir)
        else:
            self._start_remux(disc_info, job, backup_root, backup_dir)

    def _backup(self, backup_root: Path) -> Path:
        """Back up the disc, showing the remux alongside if one is running."""
        if self._pending is None or self._pending.remux.done():
            return create_backup(self._settings, backup_root)
        with ConcurrentProgress() as progress:
            self._remux_display = progress.make_callback("remux")
            try:
                return create_backup(
                    self._settings, backup_root, progress.make_callback("backup")
                )
            finally:
                self._remux_display = None

    def _choose_possible_job(self, disc_info: DiscInfo) -> RipJob | None:
        """Let the user pick a job, again if its destination is taken."""
        while job := choose_job(self._settings, disc_info):
            try:
                check_destination(self._settings, job)
            except FileExistsError as exc:
                console.print(f"  [red]{exc}[/]")
                continue
            return job
        return None

    def _start_remux(
        self, disc_info: DiscInfo, job: RipJob, backup_root: Path, backup_dir: Path
    ) -> None:
        remux = self._executor.submit(
            remux_job, self._settings, job, backup_dir, self._on_remux_progress
        )
        self._pending = _PendingRip(remux, disc_info, job, backup_root)

    def _on_remux_progress(self, progress: RipProgress) -> None:
        display = self._remux_display
        if display:
            display(progress)

    def _run_multi_disc(
        self, disc_info: DiscInfo, job: RipJob, backup_root: Path, backup_dir: Path
    ) -> None:
        """Multi-disc rips use the drive throughout, so they cannot overlap."""
        try:
            with report_outcome(self._dispatcher, job.name, disc_info.name):
                run_job(self._settings, disc_info, job, backup_dir, self._dispatcher)
        except (RipCancelledError, MakeMKVError, OSError) as exc:
            logger.debug("Multi-disc rip failed", exc_info=True)
            console.print(f"\n  [red]Error: {exc}[/]")
            return
        self._finished_backups.append(backup_root)

    def _finish_pending(self) -> None:
        """Wait for the background remux, then organize its files."""
        pending = self._pending
        if pending is None:
            return
        if not pending.remux.done():
            console.print(f"  [dim]Waiting for {pending.job.name} to finish...[/]")
            with ConcurrentProgress() as progress:
                self._remux_display = progress.make_callback("remux")
                try:
                    wait([pending.remux])
                finally:
                    self._remux_display = None

        self._pending = None
        job, disc_info = pending.job, pending.disc_info
        try:
            with report_outcome(self._dispatcher, job.name, disc_info.name):
                created = pending.remux.result()
                organize_job(self._settings, disc_info, job, created, self._dispatcher)
        except (RipCancelledError, MakeMKVError, OSError) as exc:
            logger.debug("Finishing %s failed", job.name, exc_info=True)
            console.print(f"  [red]{job.name}: {exc}[/]")
            console.print(f"  [dim]Backup kept in {pending.backup_root}[/]")
            return
        self._finished_backups.append(pending.backup_root)

    def _finish_last_disc(self) -> None:
        try:
            self._finish_pending()
        except KeyboardInterrupt:
            console.print("\n  [yellow]Cancelling...[/]")
            cancel_all_rips()
            self._finish_pending()

    def _wait_for_next_disc(self) -> bool:
        """Ask for another disc. Returns False when the user is done."""
        eject_disc(self._settings.device)
        self._dispatcher.notify(
            NotificationEvent(EventType.INSERT_DISC, "Insert next disc")
        )
        while True:
            answer = ask("Insert next disc and press Enter (or 'done' to finish): ")
            if answer is None or answer.lower() in _DONE_COMMANDS:
                return False
            console.print("  [dim]Waiting for disc...[/]")
            if wait_for_disc(self._settings.device, _DISC_WAIT_SECONDS):
                return True
            console.print("  [red]No disc detected[/]")

    def _handle_interrupt(self) -> bool:
        """Ctrl+C has stopped the current disc; ask about the rest.

        The background remux is unaffected unless the user aborts. Returns
        True to carry on with another disc.
        """
        console.print("\n  [yellow bold]Current disc stopped.[/]\n")
        choice = show_menu(
            "What next?",
            [
                "Continue with the next disc",
                "Finish the disc being remuxed, then stop",
                "Abort everything",
            ],
        )
        if choice == 0:
            return self._wait_for_next_disc()
        if choice != 1:
            cancel_all_rips()
        return False

    def _new_backup_root(self) -> Path:
        """Pick an unused backup folder, so kept backups are never replaced."""
        number = 1
        while (root := self._backup_root(number)).exists():
            number += 1
        return root

    def _backup_root(self, number: int) -> Path:
        return self._settings.staging_dir / f"{_BACKUP_PREFIX}{number}"

    def _mention_old_backups(self) -> None:
        old = sorted(self._settings.staging_dir.glob(f"{_BACKUP_PREFIX}*"))
        if old:
            console.print(f"  [yellow]{len(old)} backup(s) left from earlier runs:[/]")
            for path in old:
                console.print(f"    {path}")
            console.print("  [dim]Delete them to free space.[/]\n")

    def _offer_backup_cleanup(self) -> None:
        if not self._finished_backups:
            return
        console.print(f"\n  {len(self._finished_backups)} finished backup(s):")
        for path in self._finished_backups:
            console.print(f"    {path}")
        if ask_yes_no("Delete them?", default=False):
            for path in self._finished_backups:
                shutil.rmtree(path)
            console.print("  [dim]Backups removed.[/]")
        else:
            console.print("  [dim]Backups kept.[/]")
