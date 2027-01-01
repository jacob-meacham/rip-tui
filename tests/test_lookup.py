"""Tests for the synchronous metadata lookups."""

import pytest

from ripper.core.disc import MediaType
from ripper.metadata import lookup
from ripper.metadata.lookup import TitleMatch
from ripper.metadata.tmdb import TMDbClient


@pytest.fixture
def tmdb(settings, monkeypatch):
    """Serve canned TMDb responses by endpoint."""
    settings.tmdb_api_key = "key"
    responses: dict[str, dict] = {}

    async def _get(self, endpoint, params=None):
        return responses[endpoint]

    monkeypatch.setattr(TMDbClient, "_get", _get)
    return responses


def test_year_in_the_name_picks_between_remakes(tmdb, settings):
    tmdb["search/movie"] = {
        "results": [
            {"id": 1, "title": "Dune", "release_date": "1984-12-14"},
            {"id": 2, "title": "Dune", "release_date": "2021-09-15"},
        ]
    }
    match = lookup.lookup_title(settings, "Dune (2021)", MediaType.MOVIE)
    assert match == TitleMatch(2, "Dune", 2021)


def test_episode_runtimes_are_in_seconds_and_skip_unknown(tmdb, settings):
    tmdb["search/tv"] = {
        "results": [{"id": 9, "name": "Scrubs", "first_air_date": None}]
    }
    tmdb["tv/9/season/1"] = {
        "episodes": [
            {"episode_number": 1, "runtime": 22},
            {"episode_number": 2, "runtime": None},
        ]
    }
    assert lookup.lookup_episode_runtimes(settings, "Scrubs (2001)", 1) == [(1, 1320)]


def test_unexpected_response_is_logged_not_raised(tmdb, settings, caplog):
    assert lookup.lookup_title(settings, "Dune", MediaType.MOVIE) is None
    assert "TMDb lookup failed" in caplog.text


def test_no_key_means_no_lookup(settings):
    assert lookup.lookup_title(settings, "Dune", MediaType.MOVIE) is None
    assert lookup.lookup_episode_runtimes(settings, "Scrubs", 1) == []
