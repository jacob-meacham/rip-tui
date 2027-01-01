"""Tests for finding shows, seasons and episodes already in the library."""

import pytest

from ripper.core.library import find_season_dir, find_show_dir, next_episode


def test_show_without_year_reuses_the_existing_folder(settings):
    existing = settings.tv_dir / "Scrubs (2001)"
    existing.mkdir(parents=True)
    assert find_show_dir(settings, "scrubs") == existing


def test_show_name_shared_by_two_shows_is_not_guessed(settings):
    for year in (1978, 2004):
        (settings.tv_dir / f"Battlestar Galactica ({year})").mkdir(parents=True)
    expected = settings.tv_dir / "Battlestar Galactica"
    assert find_show_dir(settings, "Battlestar Galactica") == expected


@pytest.mark.parametrize("existing", ["Season 1", "Season 01"])
def test_existing_season_folder_is_reused(tmp_path, existing):
    (tmp_path / existing).mkdir()
    assert find_season_dir(tmp_path, 1).name == existing


@pytest.mark.parametrize(("season", "expected"), [(1, "Season 1"), (0, "Season 00")])
def test_new_season_folder_follows_library_convention(tmp_path, season, expected):
    assert find_season_dir(tmp_path, season).name == expected


def test_next_episode_follows_those_present(settings):
    season = settings.tv_dir / "Scrubs (2001)" / "Season 1"
    season.mkdir(parents=True)
    for name in ("Scrubs S01E01 Pilot.mkv", "Scrubs - S01E02-E03.mkv", "S02E09.mkv"):
        (season / name).touch()
    assert next_episode(settings, "Scrubs", 1) == 4


def test_next_episode_of_a_new_show_is_one(settings):
    assert next_episode(settings, "Scrubs", 1) == 1
