"""Decide which disc titles are which TV episodes."""

from statistics import median
from typing import Final

from ripper.core.disc import DiscInfo, Title
from ripper.metadata.matcher import match_episodes_by_duration

_MIN_EPISODE_SECONDS: Final = 600
# Titles shorter than this fraction of a typical episode are extras
_SHORT_TITLE_RATIO: Final = 0.5
# A title within this fraction of all episodes combined is a "play all"
_PLAY_ALL_TOLERANCE: Final = 0.05


def assign_episodes(
    disc_info: DiscInfo,
    season: int,
    first_episode: int,
    episode_runtimes: list[tuple[int, int]],
) -> dict[int, int]:
    """Map title IDs to episode numbers.

    Trusts TheDiscDB first, then TMDb runtimes when they identify every title
    unambiguously, and otherwise numbers the episodes in disc order.

    Args:
        disc_info: The scanned disc.
        season: Season number being ripped.
        first_episode: Number of the first episode on this disc.
        episode_runtimes: (episode number, seconds) from TMDb; may be empty.
    """
    from_discdb = {
        title.id: title.discdb_info.episode
        for title in disc_info.titles
        if title.discdb_info
        and title.discdb_info.item_type == "Episode"
        and title.discdb_info.season == season
        and title.discdb_info.episode is not None
    }
    if from_discdb:
        return from_discdb

    episodes = likely_episodes(disc_info.titles)
    remaining = [(n, secs) for n, secs in episode_runtimes if n >= first_episode]
    by_runtime = match_episodes_by_duration(
        [(t.id, t.duration_seconds) for t in episodes], remaining
    )
    if by_runtime:
        return by_runtime
    return {t.id: n for n, t in enumerate(episodes, first_episode)}


def likely_episodes(titles: list[Title]) -> list[Title]:
    """Titles that look like episodes, in disc order.

    Leaves out short extras and the "play all" title many TV discs carry.
    """
    long_enough = [t for t in titles if t.duration_seconds >= _MIN_EPISODE_SECONDS]
    if not long_enough:
        return []
    typical = median(t.duration_seconds for t in long_enough)
    episodes = [
        t for t in long_enough if t.duration_seconds >= typical * _SHORT_TITLE_RATIO
    ]
    return [t for t in episodes if not is_play_all(t, episodes)]


def is_play_all(title: Title, titles: list[Title]) -> bool:
    """True if a title is as long as all the others put together."""
    others = [t.duration_seconds for t in titles if t is not title]
    if len(others) < 2:
        return False
    combined = sum(others)
    return abs(title.duration_seconds - combined) <= combined * _PLAY_ALL_TOLERANCE
