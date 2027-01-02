"""Get a disc ready to rip: back it up, index the backup, identify it."""

import logging
import shutil
from pathlib import Path

from ripper.config.settings import Settings
from ripper.core.disc import DiscInfo, MediaType
from ripper.core.makemkv import MakeMKVError
from ripper.core.progress import ProgressCallback
from ripper.core.ripper import backup_disc, backup_is_valid
from ripper.core.scanner import compute_hash_from_backup, scan_disc
from ripper.metadata.classifier import (
    apply_discdb_classifications,
    classify_titles,
    detect_media_type,
)
from ripper.metadata.lookup import (
    lookup_discdb_hash,
    lookup_discdb_url,
    lookup_title,
)
from ripper.metadata.matcher import clean_disc_name
from ripper.tui.display import console, print_progress
from ripper.utils.drive import check_drive

logger = logging.getLogger(__name__)

_BACKUP_DIR_NAME = ".backup"
_PARTIAL_BACKUP_DIR_NAME = ".backup.partial"


def scan_and_classify(settings: Settings, backup_dir: Path | None = None) -> DiscInfo:
    """Scan the drive, or a backup, and classify its titles by duration."""
    label = "Indexing backup..." if backup_dir else "Scanning disc..."
    with console.status(f"  {label}", spinner="dots"):
        disc_info = scan_disc(settings, backup_dir=backup_dir)
    classify_titles(disc_info.titles, settings.min_main_length)
    disc_info.media_type = detect_media_type(disc_info.titles, settings.min_main_length)
    return disc_info


def create_backup(
    settings: Settings,
    staging_dir: Path,
    on_progress: ProgressCallback | None = None,
) -> Path:
    """Backup the disc to staging_dir/.backup, replacing any backup there.

    The old backup is kept until the new one is complete, so a failed or
    cancelled attempt neither loses it nor leaves a partial one to be reused.
    """
    backup_dir = backup_path(staging_dir)
    partial_dir = staging_dir / _PARTIAL_BACKUP_DIR_NAME
    if partial_dir.exists():
        shutil.rmtree(partial_dir)
    console.print("\n  [bold]Backing up disc...[/]")
    try:
        backup_disc(partial_dir, settings, on_progress=on_progress or print_progress)
    except BaseException as exc:
        shutil.rmtree(partial_dir, ignore_errors=True)
        if isinstance(exc, MakeMKVError) and not check_drive(settings.device):
            raise MakeMKVError(
                f"{exc} There is no readable disc in {settings.device}."
            ) from exc
        raise
    console.print()
    if backup_dir.exists():
        shutil.rmtree(backup_dir)
    partial_dir.rename(backup_dir)
    return backup_dir


def load_backup(settings: Settings, backup_dir: Path) -> DiscInfo:
    """Index and identify the disc in a backup.

    Title IDs must come from the backup, not the disc: makemkvcon can number
    the same titles differently, and files are ripped from the backup.

    Raises:
        FileNotFoundError: If backup_dir is not a BDMV backup.
    """
    if not backup_is_valid(backup_dir):
        raise FileNotFoundError(
            f"Invalid backup: no BDMV/STREAM with M2TS files in {backup_dir}"
        )
    disc_info = scan_and_classify(settings, backup_dir)
    identify_disc(disc_info, backup_dir, settings)
    return disc_info


def backup_path(staging_dir: Path) -> Path:
    """Where create_backup puts the backup for a staging directory."""
    return staging_dir / _BACKUP_DIR_NAME


def identify_disc(disc_info: DiscInfo, backup_dir: Path, settings: Settings) -> None:
    """Look up what the disc is, updating disc_info in place.

    Uses TheDiscDB, which also names every title, then TMDb for just the name.
    """
    if settings.discdb_enabled:
        _identify_with_discdb(disc_info, backup_dir)
    if disc_info.title:
        return

    match = lookup_title(
        settings, clean_disc_name(disc_info.name), disc_info.media_type
    )
    if match:
        disc_info.title = match.title
        disc_info.year = match.year


def _identify_with_discdb(disc_info: DiscInfo, backup_dir: Path) -> None:
    disc_info.content_hash = compute_hash_from_backup(backup_dir)
    if disc_info.content_hash is None:
        return
    console.print(f"  Content hash: [dim]{disc_info.content_hash}[/]")

    with console.status("  [dim]Querying TheDiscDB...[/]", spinner="dots"):
        result = lookup_discdb_hash(disc_info.content_hash)
    if result is None:
        console.print("  [dim]TheDiscDB: no hash match[/]")
        result = _ask_for_discdb_url()
    if result is None:
        return

    _apply_discdb_result(disc_info, result)
    console.print(f"  [green]TheDiscDB[/]: {disc_info.title} ({disc_info.year or '?'})")


def _ask_for_discdb_url() -> dict | None:
    """Offer a manual TheDiscDB page URL when the hash is unknown."""
    try:
        url = input("  DiscDB URL (Enter to skip): ").strip()
    except EOFError:  # not a terminal
        return None
    if not url:
        return None
    with console.status("  [dim]Querying TheDiscDB by URL...[/]", spinner="dots"):
        result = lookup_discdb_url(url)
    if result is None:
        console.print("  [dim]TheDiscDB: no match for URL[/]")
    return result


def _apply_discdb_result(disc_info: DiscInfo, result: dict) -> None:
    """Populate disc_info from a DiscDB result."""
    disc_info.title = result.get("title") or None
    year = result.get("year")
    disc_info.year = int(year) if year is not None else None
    apply_discdb_classifications(disc_info.titles, result.get("titles", []))
    media_types = {"Movie": MediaType.MOVIE, "Series": MediaType.TV_SHOW}
    disc_info.media_type = media_types.get(result.get("type", ""), disc_info.media_type)
