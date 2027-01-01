"""Tests for MKV-to-title matching utilities."""

from pathlib import Path

import pytest

from ripper.core.disc import Title
from ripper.utils.matching import (
    disc_order,
    find_title_for_mkv,
    title_id_from_filename,
)


def _title(title_id: int, output_file: str = "") -> Title:
    return Title(title_id, "Test", 3600, 1_000, 10, output_file=output_file)


@pytest.mark.parametrize(
    ("filename", "expected"),
    [
        ("Dune_t03.mkv", 3),
        ("t00.mkv", 0),
        ("title05.mkv", 5),
        ("title_12.mkv", 12),
        ("Dune_T03.mkv", 3),
        ("Dune_t100.mkv", 100),
        ("T2_t00.mkv", 0),  # the disc name can look like a title ID
        ("something_else.mkv", None),
        ("part01.mkv", None),
    ],
)
def test_title_id_from_filename(filename, expected):
    assert title_id_from_filename(Path(filename)) == expected


def test_reported_output_name_wins_over_the_number_in_it():
    titles = [_title(3), _title(7, output_file="Dune_t03.mkv")]
    assert find_title_for_mkv(Path("/x/Dune_t03.mkv"), titles) is titles[1]


def test_title_ten_is_not_mistaken_for_title_one():
    titles = [_title(1), _title(10)]
    assert find_title_for_mkv(Path("title_10.mkv"), titles) is titles[1]


def test_unknown_file_matches_nothing():
    assert find_title_for_mkv(Path("unknown.mkv"), [_title(0)]) is None


def test_disc_order_sorts_numerically():
    paths = [Path("a_t10.mkv"), Path("a_t100.mkv"), Path("a_t09.mkv")]
    assert [p.name for p in sorted(paths, key=disc_order)] == [
        "a_t09.mkv",
        "a_t10.mkv",
        "a_t100.mkv",
    ]
