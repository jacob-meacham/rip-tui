"""Fuzzy title matching for disc names against TMDb results."""

import logging
import re
import string

from rapidfuzz import fuzz

logger = logging.getLogger(__name__)

# Edition and format words to strip from disc names for cleaner matching.
# Each needs a word before it, so a film actually called "Extended" survives.
DISC_NOISE_PATTERNS = [
    r" DISC ?\d+\b",
    r" D\d+\b",
    r" BD\d*\b",
    r" UHD\b",
    r" 4K\b",
    r" BLU ?RAY\b",
    r" RETAIL\b",
    r"( \d+(ST|ND|RD|TH))? ANNIVERSARY( EDITION)?\b",
    r" SPECIAL EDITION\b",
    r" EXTENDED( EDITION| CUT)?\b",
    r" DIRECTOR'?S CUT\b",
]


def clean_disc_name(disc_name: str) -> str:
    """Clean a raw disc name into a searchable title.

    Example: "DUNE_PART_TWO_DISC_1" -> "Dune Part Two"
    """
    name = " ".join(disc_name.upper().replace("_", " ").split())
    for pattern in DISC_NOISE_PATTERNS:
        name = re.sub(pattern, "", name)
    # capwords, unlike str.title(), leaves "50th" and "Howl's" alone
    return string.capwords(name)


def match_title(
    disc_name: str,
    candidates: list[dict],
    title_key: str = "title",
    threshold: int = 75,
) -> dict | None:
    """Find the best matching title from TMDb candidates.

    Args:
        disc_name: Cleaned disc name to match against.
        candidates: List of TMDb result dicts.
        title_key: Key in candidate dicts containing the title
            ("title" for movies, "name" for TV).
        threshold: Minimum fuzzy match score (0-100).

    Returns:
        Best matching candidate dict, or None if no match above threshold.
    """
    if not candidates:
        return None

    best_match: dict | None = None
    best_score = 0

    for candidate in candidates:
        candidate_title = candidate.get(title_key, "")
        score = fuzz.WRatio(disc_name, candidate_title)

        if score > best_score:
            best_score = score
            best_match = candidate

    if best_score >= threshold and best_match is not None:
        logger.info(
            "Matched '%s' -> '%s' (score: %d)",
            disc_name,
            best_match.get(title_key),
            best_score,
        )
        return best_match

    logger.info(
        "No match above threshold %d for '%s' (best: %d)",
        threshold,
        disc_name,
        best_score,
    )
    return None


def match_episodes_by_duration(
    title_durations: list[tuple[int, int]],
    episode_runtimes: list[tuple[int, int]],
    tolerance_seconds: int = 120,
) -> dict[int, int]:
    """Match disc titles to TV episodes by duration, if that is conclusive.

    TMDb runtimes are whole minutes and most shows have near-identical episode
    lengths, so picking the closest runtime would shuffle episodes. Returns a
    mapping only when every title fits exactly one episode.

    Args:
        title_durations: List of (title_id, duration_seconds) from disc.
        episode_runtimes: List of (episode_number, runtime_seconds) from TMDb.
        tolerance_seconds: Allowed difference in seconds.

    Returns:
        Dict mapping title_id -> episode_number, or {} if ambiguous.
    """
    matches: dict[int, int] = {}
    for title_id, duration in title_durations:
        candidates = [
            episode
            for episode, runtime in episode_runtimes
            if abs(duration - runtime) <= tolerance_seconds
        ]
        if len(candidates) != 1:
            return {}
        matches[title_id] = candidates[0]

    if len(set(matches.values())) != len(matches):
        return {}
    return matches
