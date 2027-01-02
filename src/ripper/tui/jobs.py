"""Plan a rip: which titles to save, and where they will go."""

from collections.abc import Callable
from dataclasses import dataclass, field
from enum import Enum
from pathlib import Path

from ripper.config.settings import Settings
from ripper.core.disc import DiscInfo, Title
from ripper.core.episodes import assign_episodes, is_play_all, likely_episodes
from ripper.core.library import (
    existing_episodes,
    find_season_dir,
    find_show_dir,
    movie_path,
    next_episode,
)
from ripper.core.organizer import find_mkv_files
from ripper.metadata.lookup import lookup_episode_runtimes


class RipMode(Enum):
    """Kinds of rip, valued by their description."""

    FULL = "Movie with all extras"
    MAIN = "Main feature only"
    MULTI = "Multi-disc movie"
    TV = "TV episodes"
    SELECT = "Selected titles"


@dataclass(frozen=True)
class RipJob:
    """Everything decided about a rip before it starts."""

    mode: RipMode
    name: str  # movie or show name, safe to use as a folder name
    titles: list[Title]
    # TV only
    season: int = 0
    episodes: dict[int, int] = field(default_factory=dict)  # title ID -> episode
    # Multi-disc only
    disc_count: int = 1
    merge: bool = True

    def staging_dir(self, settings: Settings) -> Path:
        """Where ripped files wait to be organized.

        These names are what `rip organize` recognizes.
        """
        if self.mode == RipMode.TV:
            return settings.staging_dir / f"{self.name}-S{self.season:02d}"
        return settings.staging_dir / self.name

    def disc_staging_dir(self, settings: Settings, disc_number: int) -> Path:
        """Staging for one disc of a multi-disc movie."""
        return settings.staging_dir / f"{self.name}-disc{disc_number}"


def plan_movie(disc_info: DiscInfo, name: str) -> RipJob:
    """Plan a movie with its extras."""
    return RipJob(RipMode.FULL, name, movie_titles(disc_info))


def plan_main_feature(disc_info: DiscInfo, name: str) -> RipJob:
    """Plan just the main feature.

    Raises:
        ValueError: If no title is long enough to be one.
    """
    main = disc_info.primary_main_title
    if main is None:
        raise ValueError("No main feature detected on this disc")
    return RipJob(RipMode.MAIN, name, [main])


def plan_multi_disc(
    disc_info: DiscInfo, name: str, disc_count: int, merge: bool = True
) -> RipJob:
    """Plan a movie spread over several discs, of which disc_info is the first."""
    return RipJob(
        RipMode.MULTI,
        name,
        movie_titles(disc_info),
        disc_count=disc_count,
        merge=merge,
    )


def plan_selected(disc_info: DiscInfo, name: str, selected_ids: set[int]) -> RipJob:
    """Plan specific titles, left in staging."""
    titles = [t for t in disc_info.titles if t.id in selected_ids]
    return RipJob(RipMode.SELECT, name, titles)


def plan_tv(
    settings: Settings,
    disc_info: DiscInfo,
    show: str,
    season: int,
    first_episode: Callable[[int], int | None],
) -> RipJob | None:
    """Plan a disc of TV episodes.

    Args:
        settings: Application settings.
        disc_info: The scanned disc.
        show: Show name.
        season: Season number.
        first_episode: Given the next episode missing from the library, returns
            the number of this disc's first episode, or None to cancel. Only
            called if TheDiscDB does not already know the episode numbers.

    Raises:
        ValueError: If nothing on the disc looks like an episode.
    """
    first = 1
    runtimes: list[tuple[int, int]] = []
    if not _discdb_knows_season(disc_info, season):
        chosen = first_episode(next_episode(settings, show, season))
        if chosen is None:
            return None
        first = chosen
        runtimes = lookup_episode_runtimes(settings, show, season)

    episodes = assign_episodes(disc_info, season, first, runtimes)
    if not episodes:
        raise ValueError("No titles on this disc look like episodes")
    return RipJob(
        RipMode.TV, show, _tv_titles(disc_info), season=season, episodes=episodes
    )


def movie_titles(disc_info: DiscInfo) -> list[Title]:
    """Titles worth saving from a movie disc: those DiscDB lists, else all."""
    known = [t for t in disc_info.titles if t.discdb_info or t.is_main_feature]
    if any(t.discdb_info for t in known):
        return known
    return disc_info.titles


def check_destination(settings: Settings, job: RipJob) -> None:
    """Fail before a long rip if its output could not be organized.

    Raises:
        FileExistsError: If staging has leftovers or the library has the files.
    """
    if job.mode == RipMode.MULTI:
        discs = range(1, job.disc_count + 1)
        staging_dirs = [job.disc_staging_dir(settings, n) for n in discs]
    else:
        staging_dirs = [job.staging_dir(settings)]
    for staging in staging_dirs:
        if find_mkv_files(staging):
            raise FileExistsError(
                f"Files from an earlier rip are in {staging}. "
                "Run `rip organize`, or move them away, then try again."
            )

    if job.mode == RipMode.SELECT:
        return
    if job.mode == RipMode.TV:
        season_dir = find_season_dir(find_show_dir(settings, job.name), job.season)
        present = existing_episodes(season_dir, job.season) & set(job.episodes.values())
        if present:
            numbers = ", ".join(f"E{n:02d}" for n in sorted(present))
            raise FileExistsError(f"{season_dir} already has {numbers}")
        return
    movie = movie_path(settings, job.name)
    if movie.exists():
        raise FileExistsError(f"Already in the library: {movie}")


def _discdb_knows_season(disc_info: DiscInfo, season: int) -> bool:
    return any(
        t.discdb_info
        and t.discdb_info.season == season
        and t.discdb_info.episode is not None
        for t in disc_info.titles
    )


def _tv_titles(disc_info: DiscInfo) -> list[Title]:
    """Titles worth saving from a TV disc: not "play all" duplicates."""
    known = [t for t in disc_info.titles if t.discdb_info]
    if known:
        return known
    episodes = likely_episodes(disc_info.titles)
    return [
        t
        for t in disc_info.titles
        if t in episodes or not is_play_all(t, [*episodes, t])
    ]
