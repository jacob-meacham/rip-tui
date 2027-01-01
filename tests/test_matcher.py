"""Tests for title matching and disc name cleaning."""

from ripper.metadata.matcher import (
    clean_disc_name,
    match_episodes_by_duration,
    match_title,
)


class TestCleanDiscName:
    def test_underscores_to_spaces(self):
        assert clean_disc_name("DUNE_PART_TWO") == "Dune Part Two"

    def test_strips_disc_number(self):
        assert clean_disc_name("DUNE_PART_TWO_DISC_1") == "Dune Part Two"

    def test_strips_uhd(self):
        assert clean_disc_name("INCEPTION_UHD") == "Inception"

    def test_strips_bluray(self):
        assert clean_disc_name("INCEPTION_BLURAY") == "Inception"

    def test_strips_4k(self):
        assert clean_disc_name("INCEPTION_4K") == "Inception"

    def test_complex_name(self):
        result = clean_disc_name("THE_LORD_OF_THE_RINGS_DISC_2_BD")
        assert result == "The Lord Of The Rings"

    def test_already_clean(self):
        assert clean_disc_name("INCEPTION") == "Inception"

    def test_strips_anniversary_edition(self):
        name = "Mary Poppins 50th Anniversary Edition"
        assert clean_disc_name(name) == "Mary Poppins"

    def test_keeps_a_title_that_looks_like_an_edition(self):
        assert clean_disc_name("EXTENDED") == "Extended"

    def test_apostrophes_do_not_start_a_new_word(self):
        assert clean_disc_name("HOWL'S_MOVING_CASTLE") == "Howl's Moving Castle"


class TestMatchTitle:
    def test_exact_match(self):
        candidates = [
            {"title": "Dune: Part Two", "id": 1},
            {"title": "Dune", "id": 2},
        ]
        result = match_title("Dune Part Two", candidates)
        assert result is not None
        assert result["id"] == 1

    def test_fuzzy_match(self):
        candidates = [
            {"title": "Dune: Part Two", "id": 1},
            {"title": "The Hunger Games", "id": 2},
        ]
        result = match_title("Dune Pt Two", candidates)
        assert result is not None
        assert result["id"] == 1

    def test_no_match_below_threshold(self):
        candidates = [
            {"title": "Completely Different Movie", "id": 1},
        ]
        result = match_title("Dune Part Two", candidates, threshold=80)
        assert result is None

    def test_empty_candidates(self):
        assert match_title("Dune", []) is None

    def test_tv_show_name_key(self):
        candidates = [
            {"name": "Breaking Bad", "id": 1},
            {"name": "Better Call Saul", "id": 2},
        ]
        result = match_title("Breaking Bad", candidates, title_key="name")
        assert result is not None
        assert result["id"] == 1


class TestMatchEpisodesByDuration:
    def test_distinct_runtimes_match(self):
        titles = [(0, 2700), (1, 5400)]
        episodes = [(1, 5350), (2, 2750)]
        assert match_episodes_by_duration(titles, episodes) == {0: 2, 1: 1}

    def test_ambiguous_runtimes_match_nothing(self):
        titles = [(0, 2700), (1, 2580), (2, 2640)]
        episodes = [(1, 2700), (2, 2580), (3, 2640)]
        assert match_episodes_by_duration(titles, episodes) == {}

    def test_one_title_without_an_episode_matches_nothing(self):
        assert match_episodes_by_duration([(0, 2700), (1, 900)], [(1, 2700)]) == {}

    def test_two_titles_for_one_episode_match_nothing(self):
        assert match_episodes_by_duration([(0, 2700), (1, 2710)], [(1, 2700)]) == {}
