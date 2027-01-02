"""Tests for deciding which titles are which episodes."""

from ripper.core.disc import DiscDbTitleInfo, DiscInfo, Title
from ripper.core.episodes import assign_episodes, likely_episodes


def _disc(*durations: int) -> DiscInfo:
    titles = [Title(i, f"T{i}", secs, 1, 1) for i, secs in enumerate(durations)]
    return DiscInfo("SHOW", "/dev/null", titles)


def test_play_all_and_short_extras_are_not_episodes():
    disc = _disc(5280, 1320, 1310, 1330, 1320, 200)
    assert [t.id for t in likely_episodes(disc.titles)] == [1, 2, 3, 4]


def test_double_length_pilot_is_still_an_episode():
    disc = _disc(2640, 1320, 1310, 1330)
    assert [t.id for t in likely_episodes(disc.titles)] == [0, 1, 2, 3]


def test_episodes_are_numbered_in_disc_order_from_the_first():
    disc = _disc(1300, 1350, 1320)
    assert assign_episodes(disc, 1, 5, []) == {0: 5, 1: 6, 2: 7}


def test_similar_tmdb_runtimes_do_not_shuffle_episodes():
    # Closest-match would put title 1, the longest, first
    disc = _disc(1300, 1350, 1320)
    runtimes = [(1, 1320), (2, 1320), (3, 1320)]
    assert assign_episodes(disc, 1, 1, runtimes) == {0: 1, 1: 2, 2: 3}


def test_distinct_tmdb_runtimes_correct_the_disc_order():
    disc = _disc(2700, 5400)
    assert assign_episodes(disc, 1, 1, [(1, 5400), (2, 2700)]) == {1: 1, 0: 2}


def test_discdb_numbers_win_for_the_matching_season():
    disc = _disc(1300, 1350)
    for title, episode in zip(disc.titles, (8, 7), strict=True):
        title.discdb_info = DiscDbTitleInfo("x", "Ep", "Episode", 2, episode)
    assert assign_episodes(disc, 2, 1, []) == {0: 8, 1: 7}
    assert assign_episodes(disc, 3, 1, []) == {0: 1, 1: 2}
