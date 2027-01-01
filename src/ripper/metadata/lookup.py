"""Synchronous metadata lookups for the command line flows.

A lookup that fails returns None rather than raising: metadata is optional, and
a network problem must not throw away an hour-long disc backup.
"""

import asyncio
import logging
import re
from collections.abc import Awaitable, Callable
from dataclasses import dataclass
from typing import Final, TypeVar

from ripper.config.settings import Settings
from ripper.core.disc import MediaType
from ripper.metadata.discdb import DiscDbClient
from ripper.metadata.matcher import match_title
from ripper.metadata.tmdb import TMDbClient

logger = logging.getLogger(__name__)

_YEAR_SUFFIX_RE: Final = re.compile(r"\s*\((\d{4})\)$")

T = TypeVar("T")


@dataclass(frozen=True, slots=True)
class TitleMatch:
    """A movie or show identified by TMDb."""

    tmdb_id: int
    title: str
    year: int | None


def lookup_discdb_hash(content_hash: str) -> dict | None:
    """Identify a disc on TheDiscDB by its content hash."""
    return _with_discdb(lambda client: client.lookup_disc(content_hash))


def lookup_discdb_url(url: str) -> dict | None:
    """Fetch a disc from TheDiscDB by its page URL."""
    return _with_discdb(lambda client: client.lookup_disc_by_url(url))


def lookup_title(
    settings: Settings, name: str, media_type: MediaType
) -> TitleMatch | None:
    """Find a movie or show on TMDb by name."""
    if not settings.auto_lookup or not settings.tmdb_api_key:
        return None
    return _with_tmdb(settings, lambda c: _find_title(c, settings, name, media_type))


def lookup_episode_runtimes(
    settings: Settings, show: str, season: int
) -> list[tuple[int, int]]:
    """(episode number, runtime in seconds) for a season, or [] if unknown."""
    if not settings.tmdb_api_key:
        return []

    async def _fetch(client: TMDbClient) -> list[tuple[int, int]]:
        match = await _find_title(client, settings, show, MediaType.TV_SHOW)
        if match is None:
            return []
        episodes = await client.get_season_episodes(match.tmdb_id, season)
        return [
            (ep["episode_number"], ep["runtime"] * 60)
            for ep in episodes
            if ep.get("runtime")
        ]

    return _with_tmdb(settings, _fetch) or []


async def _find_title(
    client: TMDbClient, settings: Settings, name: str, media_type: MediaType
) -> TitleMatch | None:
    query = _YEAR_SUFFIX_RE.sub("", name)
    if media_type == MediaType.TV_SHOW:
        title_key, date_key = "name", "first_air_date"
        results = await client.search_tv(query)
    else:
        title_key, date_key = "title", "release_date"
        results = await client.search_movie(query)

    year_given = _YEAR_SUFFIX_RE.search(name)
    if year_given:
        same_year = [
            r
            for r in results
            if str(r.get(date_key) or "").startswith(year_given.group(1))
        ]
        results = same_year or results

    match = match_title(
        query, results, title_key=title_key, threshold=settings.fuzzy_threshold
    )
    if match is None:
        return None
    year = str(match.get(date_key) or "")[:4]
    return TitleMatch(
        tmdb_id=match["id"],
        title=match[title_key],
        year=int(year) if year else None,
    )


def _with_discdb(call: Callable[[DiscDbClient], Awaitable[T]]) -> T | None:
    return _run("TheDiscDB", DiscDbClient(), call)


def _with_tmdb(
    settings: Settings, call: Callable[[TMDbClient], Awaitable[T]]
) -> T | None:
    return _run("TMDb", TMDbClient(settings.tmdb_api_key), call)


ClientT = TypeVar("ClientT", DiscDbClient, TMDbClient)


def _run(
    service: str, client: ClientT, call: Callable[[ClientT], Awaitable[T]]
) -> T | None:
    async def _call_and_close() -> T:
        try:
            return await call(client)
        finally:
            await client.close()

    try:
        return asyncio.run(_call_and_close())
    except Exception:
        # Broad on purpose: see the module docstring. Includes unexpected
        # response shapes from a third-party API.
        logger.warning("%s lookup failed", service, exc_info=True)
        return None
