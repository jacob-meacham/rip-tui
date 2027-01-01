"""File organization for Emby-compatible folder structures.

Naming follows https://emby.media/support/articles/Movie-Naming.html and
TV-Naming.html. Nothing here overwrites a file already in the library.
"""

import logging
import re
import shutil
import subprocess
from dataclasses import dataclass, field
from pathlib import Path
from typing import Final

from ripper.config.settings import Settings
from ripper.core.disc import ExtraType
from ripper.core.library import (
    find_season_dir,
    find_show_dir,
    movie_path,
    next_episode,
)
from ripper.metadata.classifier import classify_extra
from ripper.utils.formatting import sanitize_filename
from ripper.utils.matching import disc_order

logger = logging.getLogger(__name__)

_MULTI_DISC_DIR_RE: Final = re.compile(
    r"^(?P<name>.+)-disc(?P<disc>\d+)$", re.IGNORECASE
)
_TV_SEASON_DIR_RE: Final = re.compile(
    r"^(?P<show>.+)-s(?P<season>\d{1,2})$", re.IGNORECASE
)
# mkvmerge exits 1 when it succeeded but printed warnings
_MKVMERGE_OK: Final = (0, 1)


@dataclass
class ReorganizeStagingResult:
    """Result summary for a staging reorganization pass."""

    movies: list[Path] = field(default_factory=list)
    tv: list[Path] = field(default_factory=list)
    multi_disc: list[Path] = field(default_factory=list)
    skipped: list[Path] = field(default_factory=list)
    errors: list[tuple[Path, str]] = field(default_factory=list)

    @property
    def processed_count(self) -> int:
        return len(self.movies) + len(self.tv) + len(self.multi_disc)


@dataclass
class MovieFiles:
    """What each ripped file of a movie is."""

    main: Path
    # Other cuts of the movie, which Emby offers as selectable versions
    versions: list[Path] = field(default_factory=list)
    extras: dict[Path, ExtraType] = field(default_factory=dict)
    # Curated names for versions and extras, where known
    names: dict[Path, str] = field(default_factory=dict)


def find_mkv_files(root: Path) -> list[Path]:
    """Return MKV files under root (recursive, case-insensitive), largest first."""
    if not root.exists():
        return []
    mkvs = [
        path
        for path in root.rglob("*")
        if path.is_file() and path.suffix.lower() == ".mkv"
    ]
    return sorted(mkvs, key=lambda p: p.stat().st_size, reverse=True)


def guess_movie_files(staging_dir: Path) -> MovieFiles:
    """Treat the largest file as the movie and classify the rest by name."""
    mkvs = find_mkv_files(staging_dir)
    if not mkvs:
        raise FileNotFoundError(f"No MKV files found in {staging_dir}")
    return MovieFiles(
        main=mkvs[0], extras={m: classify_extra(m.stem) for m in mkvs[1:]}
    )


def reorganize_staging(
    settings: Settings, staging_root: Path | None = None
) -> ReorganizeStagingResult:
    """Organize existing rip folders in a staging directory.

    Expected folder patterns under staging root:
    - Movie: `<Movie Name (Year)>`
    - TV season: `<Show Name>-S01`
    - Multi-disc: `<Movie Name>-disc1`, `<Movie Name>-disc2`, ...

    Hidden folders are disc backups and are left alone.
    """
    root = staging_root or settings.staging_dir
    result = ReorganizeStagingResult()
    if not root.is_dir():
        return result

    multi_disc_groups: dict[str, list[tuple[int, Path]]] = {}
    for entry in sorted(root.iterdir(), key=lambda p: p.name.lower()):
        if not entry.is_dir() or entry.name.startswith("."):
            continue
        if not find_mkv_files(entry):
            result.skipped.append(entry)
            _remove_if_empty(entry)
        elif match := _MULTI_DISC_DIR_RE.match(entry.name):
            group = multi_disc_groups.setdefault(match.group("name").strip(), [])
            group.append((int(match.group("disc")), entry))
        else:
            _reorganize_entry(entry, settings, result)

    for movie_name, grouped in sorted(multi_disc_groups.items()):
        disc_dirs = [path for _, path in sorted(grouped)]
        try:
            discs = [guess_movie_files(disc_dir) for disc_dir in disc_dirs]
            result.multi_disc.append(
                organize_multi_disc(disc_dirs, discs, movie_name, settings)
            )
        except OSError as exc:
            logger.debug("Organizing %s failed", movie_name, exc_info=True)
            result.errors.extend((disc_dir, str(exc)) for disc_dir in disc_dirs)
    return result


def _reorganize_entry(
    entry: Path, settings: Settings, result: ReorganizeStagingResult
) -> None:
    """Organize one single-disc staging folder, recording the outcome."""
    try:
        if match := _TV_SEASON_DIR_RE.match(entry.name):
            show, season = match.group("show").strip(), int(match.group("season"))
            first = next_episode(settings, show, season)
            in_disc_order = sorted(find_mkv_files(entry), key=disc_order)
            episode_map = {mkv: n for n, mkv in enumerate(in_disc_order, first)}
            result.tv.append(organize_tv(entry, show, season, episode_map, settings))
        else:
            files = guess_movie_files(entry)
            result.movies.append(organize_movie(entry, entry.name, files, settings))
    except OSError as exc:
        logger.debug("Organizing %s failed", entry, exc_info=True)
        result.errors.append((entry, str(exc)))


def organize_movie(
    staging_dir: Path, movie_name: str, files: MovieFiles, settings: Settings
) -> Path:
    """Move a ripped movie into the Emby movie library.

    Args:
        staging_dir: Directory containing the ripped MKV files.
        movie_name: Movie name with year, e.g. "Dune (2021)".
        files: What each ripped file is.
        settings: Application settings.

    Returns:
        Path to the organized movie directory.

    Raises:
        FileExistsError: If the movie is already in the library.
    """
    main_dest = movie_path(settings, movie_name)
    _require_absent(main_dest)
    dest = main_dest.parent
    dest.mkdir(parents=True, exist_ok=True)

    logger.info("Main feature: %s -> %s", files.main.name, main_dest.name)
    shutil.move(files.main, main_dest)

    for number, version in enumerate(files.versions, 2):
        label = _version_label(files.names.get(version), movie_name, number)
        _move_unique(version, dest / f"{movie_name} - {label}.mkv")

    _move_extras(files, dest)
    _remove_if_empty(staging_dir)
    logger.info("Movie organized: %s", dest)
    return dest


def organize_tv(
    staging_dir: Path,
    show_name: str,
    season_num: int,
    episode_map: dict[Path, int],
    settings: Settings,
    extras: dict[Path, ExtraType] | None = None,
    names: dict[Path, str] | None = None,
) -> Path:
    """Move ripped files into the Emby TV library.

    Args:
        staging_dir: Directory containing the ripped MKV files.
        show_name: TV show name, e.g. "Seinfeld".
        season_num: Season number.
        episode_map: Mapping of file paths to episode numbers.
        settings: Application settings.
        extras: Files that are season extras rather than episodes.
        names: Curated names for extras, where known.

    Returns:
        Path to the organized season directory.

    Raises:
        FileExistsError: If any episode is already in the library.
    """
    show_dir = find_show_dir(settings, show_name)
    season_dir = find_season_dir(show_dir, season_num)
    destinations = {
        mkv: season_dir / f"{show_dir.name} - S{season_num:02d}E{episode:02d}.mkv"
        for mkv, episode in episode_map.items()
    }
    # Check them all first so a conflict never leaves a season half moved.
    for dest in destinations.values():
        _require_absent(dest)

    season_dir.mkdir(parents=True, exist_ok=True)
    for mkv, dest in destinations.items():
        logger.info("  -> %s", dest.name)
        shutil.move(mkv, dest)

    _move_named_extras(extras or {}, names or {}, season_dir)
    _remove_if_empty(staging_dir)
    logger.info("TV episodes organized: %s", season_dir)
    return season_dir


def organize_multi_disc(
    disc_dirs: list[Path],
    discs: list[MovieFiles],
    movie_name: str,
    settings: Settings,
    merge: bool = True,
) -> Path:
    """Organize a movie that spans several discs.

    Joins the main feature segments, or keeps them as parts Emby plays back to
    back, and collects extras from all discs.

    Returns:
        Path to the organized movie directory.

    Raises:
        FileExistsError: If the movie is already in the library.
    """
    main_dest = movie_path(settings, movie_name)
    dest = main_dest.parent
    segments = [disc.main for disc in discs]
    parts = [
        dest / f"{movie_name}-part{number}.mkv"
        for number in range(1, len(segments) + 1)
    ]
    for path in (main_dest, *parts):
        _require_absent(path)
    dest.mkdir(parents=True, exist_ok=True)

    if len(segments) == 1:
        shutil.move(segments[0], main_dest)
    elif not (merge and _merge_segments(segments, main_dest)):
        for segment, part in zip(segments, parts, strict=True):
            shutil.move(segment, part)

    for disc in discs:
        _move_extras(disc, dest)
    for disc_dir in disc_dirs:
        _remove_if_empty(disc_dir)
    logger.info("Multi-disc movie organized: %s", dest)
    return dest


def _merge_segments(segments: list[Path], output: Path) -> bool:
    """Join MKV segments with mkvmerge. Returns False if that did not work.

    Merges in staging and then moves the result, so Emby never indexes a
    half-written file.
    """
    if not shutil.which("mkvmerge"):
        logger.warning("mkvmerge not found, keeping separate parts")
        return False

    partial = segments[0].with_name("merged.mkv.partial")
    command = ["mkvmerge", "-o", str(partial), str(segments[0])]
    for segment in segments[1:]:
        command.extend(["+", str(segment)])

    logger.info("Merging %d segments with mkvmerge...", len(segments))
    result = subprocess.run(command, capture_output=True, text=True)
    if result.returncode not in _MKVMERGE_OK:
        # mkvmerge reports errors on stdout
        logger.warning(
            "mkvmerge failed, keeping separate parts: %s", result.stdout.strip()
        )
        partial.unlink(missing_ok=True)
        return False

    shutil.move(partial, output)
    for segment in segments:
        segment.unlink()
    return True


def _version_label(name: str | None, movie_name: str, number: int) -> str:
    """Label for an alternate version, e.g. "Extended Cut" or "Version 2"."""
    label = sanitize_filename(name) if name else ""
    if not label or movie_name.casefold().startswith(label.casefold()):
        return f"Version {number}"
    return label


def _move_extras(files: MovieFiles, dest: Path) -> None:
    _move_named_extras(files.extras, files.names, dest)


def _move_named_extras(
    extras: dict[Path, ExtraType], names: dict[Path, str], dest: Path
) -> None:
    """Move extras into their Emby category folders under dest."""
    for extra, extra_type in extras.items():
        extra_dir = dest / extra_type.value
        extra_dir.mkdir(parents=True, exist_ok=True)
        name = sanitize_filename(names.get(extra) or extra.stem)
        moved = _move_unique(extra, extra_dir / f"{name}.mkv")
        logger.info("  -> %s/%s", extra_type.value, moved.name)


def _require_absent(path: Path) -> None:
    if path.exists():
        raise FileExistsError(f"Already in the library, not overwriting: {path}")


def _move_unique(source: Path, dest: Path) -> Path:
    """Move a file, adding " (2)" etc. if the name is taken."""
    target = dest
    number = 2
    while target.exists():
        target = dest.with_name(f"{dest.stem} ({number}){dest.suffix}")
        number += 1
    shutil.move(source, target)
    return target


def _remove_if_empty(path: Path) -> None:
    """Remove path and any empty subdirectories beneath it."""
    try:
        # Deepest first, so parents are empty by the time they are checked.
        for directory in sorted(
            (p for p in [path, *path.rglob("*")] if p.is_dir()),
            key=lambda p: len(p.parts),
            reverse=True,
        ):
            if not any(directory.iterdir()):
                directory.rmdir()
    except OSError:
        logger.warning("Could not remove directory %s", path, exc_info=True)
