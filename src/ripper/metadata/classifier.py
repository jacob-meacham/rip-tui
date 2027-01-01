"""Classify disc titles as main features, extras types, or TV episodes."""

import logging
import re

from ripper.core.disc import DiscDbTitleInfo, ExtraType, MediaType, Title

logger = logging.getLogger(__name__)

# Patterns for auto-classifying extras by title name
EXTRA_PATTERNS: list[tuple[re.Pattern[str], ExtraType]] = [
    (
        re.compile(
            r"behind the scenes|making of|bts|how .* made",
            re.IGNORECASE,
        ),
        ExtraType.BEHIND_THE_SCENES,
    ),
    (
        re.compile(r"deleted|extended scene|alternate", re.IGNORECASE),
        ExtraType.DELETED_SCENES,
    ),
    (
        re.compile(
            r"featurette|documentary|special feature",
            re.IGNORECASE,
        ),
        ExtraType.FEATURETTES,
    ),
    (
        re.compile(r"interview|q\s*&\s*a|conversation", re.IGNORECASE),
        ExtraType.INTERVIEWS,
    ),
    (
        re.compile(r"trailer|teaser|preview", re.IGNORECASE),
        ExtraType.TRAILERS,
    ),
    (
        re.compile(r"short film|short$", re.IGNORECASE),
        ExtraType.SHORTS,
    ),
    (
        re.compile(r"scene\b", re.IGNORECASE),
        ExtraType.SCENES,
    ),
]


def classify_extra(title_name: str) -> ExtraType:
    """Classify an extra by its title name using pattern matching.

    Returns the best matching ExtraType, or EXTRAS as fallback.
    """
    for pattern, extra_type in EXTRA_PATTERNS:
        if pattern.search(title_name):
            return extra_type
    return ExtraType.EXTRAS


def classify_titles(titles: list[Title], min_main_length: int = 3600) -> None:
    """Classify all titles on a disc in-place.

    Sets is_main_feature and suggested_extra_type on each title.
    """
    for title in titles:
        if title.duration_seconds >= min_main_length:
            title.is_main_feature = True
        else:
            title.is_main_feature = False
            title.suggested_extra_type = classify_extra(title.name)


def apply_discdb_classifications(
    titles: list[Title], discdb_titles: list[dict]
) -> None:
    """Apply TheDiscDB title classifications in-place.

    Args:
        titles: Disc titles to classify.
        discdb_titles: Title dicts from DiscDbClient.lookup_disc().
    """
    # If DiscDB identifies any MainMovie, demote all duration-based
    # main features first — only DiscDB MainMovie titles should be main.
    if any(entry.get("item_type") == "MainMovie" for entry in discdb_titles):
        for title in titles:
            if title.is_main_feature:
                title.is_main_feature = False
                title.suggested_extra_type = classify_extra(title.name)

    for title, entry in _match_by_source(titles, discdb_titles):
        logger.debug(
            "Title %d (%s) matched DiscDB %s (%s)",
            title.id,
            title.source_file,
            entry.get("source_file"),
            entry.get("item_type"),
        )
        _apply_entry(title, entry)


def _match_by_source(
    titles: list[Title],
    entries: list[dict],
) -> list[tuple[Title, dict]]:
    """Pair titles with DiscDB entries by source file.

    Exact names win. Only entries left over are then matched by stem, since
    DiscDB may say mpls where MakeMKV says m2ts. Each entry is used once:
    a disc can carry both 00200.mpls and 00200.m2ts, and giving both titles
    the same entry files a second copy of the movie as an extra.
    """
    unclaimed = [entry for entry in entries if entry.get("source_file")]
    unmatched = [title for title in titles if title.source_file]
    pairs: list[tuple[Title, dict]] = []

    for normalize in (str, _source_stem):
        by_source = {normalize(e["source_file"]): e for e in reversed(unclaimed)}
        still_unmatched: list[Title] = []
        for title in unmatched:
            entry = by_source.pop(normalize(title.source_file), None)
            if entry is None:
                still_unmatched.append(title)
                continue
            pairs.append((title, entry))
            unclaimed.remove(entry)
        unmatched = still_unmatched
    return pairs


def _source_stem(source_file: str) -> str:
    return source_file.rsplit(".", 1)[0]


def _apply_entry(title: Title, entry: dict) -> None:
    """Classify one title from its DiscDB entry."""
    item_type = entry.get("item_type", "")
    item_title = entry.get("item_title", "")
    title.discdb_info = DiscDbTitleInfo(
        source_file=entry.get("source_file", ""),
        item_title=item_title,
        item_type=item_type,
        season=_to_int(entry.get("season")),
        episode=_to_int(entry.get("episode")),
    )
    title.is_main_feature = item_type == "MainMovie"
    match item_type:
        case "MainMovie" | "Episode":
            title.suggested_extra_type = None
        case "Trailer":
            title.suggested_extra_type = ExtraType.TRAILERS
        case "DeletedScene":
            title.suggested_extra_type = ExtraType.DELETED_SCENES
        case _:
            # "Extra" or unknown type — classify by curated title
            title.suggested_extra_type = classify_extra(item_title)


def _to_int(value: object) -> int | None:
    """DiscDB serves season and episode as strings; None if not a number."""
    text = str(value)
    return int(text) if text.isdigit() else None


def detect_media_type(
    titles: list[Title],
    min_main_length: int = 3600,
    discdb_type: str | None = None,
) -> MediaType:
    """Detect whether a disc is a movie or TV show based on title patterns.

    If discdb_type is provided, maps "Movie" -> MOVIE, "Series" -> TV_SHOW
    directly before falling through to heuristics.

    Heuristics:
    - Single long title (>= min_main_length) with shorter extras -> MOVIE
    - Multiple titles of similar length (20-60 min) -> TV_SHOW
    - Otherwise -> UNKNOWN
    """
    if discdb_type:
        discdb_map = {"Movie": MediaType.MOVIE, "Series": MediaType.TV_SHOW}
        if discdb_type in discdb_map:
            return discdb_map[discdb_type]

    long_titles = [t for t in titles if t.duration_seconds >= min_main_length]
    medium_titles = [t for t in titles if 1200 <= t.duration_seconds < min_main_length]

    # Single long title = movie
    if len(long_titles) == 1:
        return MediaType.MOVIE

    # Multiple long titles could be multi-feature disc
    if len(long_titles) > 1:
        return MediaType.MOVIE

    # Multiple medium-length titles (20-60 min) suggests TV episodes
    if len(medium_titles) >= 3:
        return MediaType.TV_SHOW

    return MediaType.UNKNOWN
