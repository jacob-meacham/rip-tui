"""Tests for identifying ripped files."""

import pytest

from ripper.core.disc import DiscDbTitleInfo, DiscInfo, ExtraType, Title
from ripper.core.makemkv import MakeMKVError
from ripper.notifications import NotificationDispatcher
from ripper.tui.flows import identify_movie_files

QUIET = NotificationDispatcher([])


def _title(number: int, size: int, item_type: str, name: str) -> Title:
    return Title(
        number,
        "DISC",
        7200,
        size,
        1,
        is_main_feature=item_type == "MainMovie",
        suggested_extra_type=ExtraType.TRAILERS if item_type == "Trailer" else None,
        discdb_info=DiscDbTitleInfo("x", name, item_type),
    )


def _create(tmp_path, *numbers: int):
    paths = [tmp_path / f"DISC_t{n:02d}.mkv" for n in numbers]
    for path in paths:
        path.touch()
    return paths


def test_largest_main_title_is_the_movie_and_other_cuts_are_versions(tmp_path):
    disc = DiscInfo(
        "DISC",
        "",
        [
            _title(0, 50, "MainMovie", "Theatrical Cut"),
            _title(1, 90, "MainMovie", "Extended Cut"),
            _title(2, 5, "Trailer", "Teaser"),
        ],
    )
    theatrical, extended, teaser = _create(tmp_path, 0, 1, 2)
    files = identify_movie_files(disc, [theatrical, extended, teaser], QUIET)
    assert files.main == extended
    assert files.versions == [theatrical]
    assert files.extras == {teaser: ExtraType.TRAILERS}
    assert files.names[teaser] == "Teaser"


def test_missing_main_feature_is_an_error_not_a_guess(tmp_path):
    disc = DiscInfo("DISC", "", [_title(0, 50, "MainMovie", "Movie")])
    with pytest.raises(MakeMKVError, match="main feature"):
        identify_movie_files(disc, _create(tmp_path, 1), QUIET)
