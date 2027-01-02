"""Find where things live in the existing Emby library."""

import re
from pathlib import Path
from typing import Final

from ripper.config.settings import Settings

_YEAR_SUFFIX_RE: Final = re.compile(r"\s*\(\d{4}\)$")
_SEASON_DIR_RE: Final = re.compile(r"^season\s*(\d+)$", re.IGNORECASE)
_EPISODE_RE: Final = re.compile(r"S(\d{1,2})((?:-?E\d{1,3})+)", re.IGNORECASE)


def movie_path(settings: Settings, movie_name: str) -> Path:
    """Path of a movie's main file."""
    return settings.movies_dir / movie_name / f"{movie_name}.mkv"


def find_show_dir(settings: Settings, show_name: str) -> Path:
    """Folder for a show, reusing an existing one that differs only by year.

    "Scrubs" resolves to an existing "Scrubs (2001)", so a new disc does not
    create a second copy of the show in Emby.
    """
    exact = settings.tv_dir / show_name
    if exact.is_dir() or _YEAR_SUFFIX_RE.search(show_name):
        return exact
    matches = [
        entry
        for entry in _subdirs(settings.tv_dir)
        if _YEAR_SUFFIX_RE.sub("", entry.name).casefold() == show_name.casefold()
    ]
    # Two shows can share a name (a remake); don't guess between them.
    return matches[0] if len(matches) == 1 else exact


def find_season_dir(show_dir: Path, season: int) -> Path:
    """Folder for a season, reusing "Season 1" or "Season 01" if present."""
    for entry in _subdirs(show_dir):
        match = _SEASON_DIR_RE.match(entry.name)
        if match and int(match.group(1)) == season:
            return entry
    return show_dir / (f"Season {season}" if season else "Season 00")


def existing_episodes(season_dir: Path, season: int) -> set[int]:
    """Episode numbers already in a season folder."""
    episodes: set[int] = set()
    if not season_dir.is_dir():
        return episodes
    for path in season_dir.iterdir():
        match = _EPISODE_RE.search(path.name)
        if match and int(match.group(1)) == season:
            episodes.update(int(n) for n in re.findall(r"\d+", match.group(2)))
    return episodes


def next_episode(settings: Settings, show_name: str, season: int) -> int:
    """First episode number after those already in the library."""
    season_dir = find_season_dir(find_show_dir(settings, show_name), season)
    return max(existing_episodes(season_dir, season), default=0) + 1


def _subdirs(path: Path) -> list[Path]:
    if not path.is_dir():
        return []
    return sorted(entry for entry in path.iterdir() if entry.is_dir())
