"""Tests for backing up, indexing and identifying a disc."""

import pytest

from ripper.core.disc import MediaType
from ripper.core.makemkv import MakeMKVError
from ripper.metadata.lookup import TitleMatch
from ripper.tui import prepare

DISCDB = {
    "title": "Dune",
    "year": 2021,
    "type": "Movie",
    "titles": [
        {"source_file": "b.mpls", "item_title": "Dune", "item_type": "MainMovie"}
    ],
}


@pytest.fixture
def backup(settings, insert_disc):
    settings.discdb_enabled = True
    insert_disc([("a.mpls", 7200, 90), ("b.mpls", 7200, 80)], name="DUNE_DISC_1")
    return prepare.create_backup(settings, settings.staging_dir)


def test_discdb_match_names_the_disc_and_its_movie(backup, settings, monkeypatch):
    monkeypatch.setattr(prepare, "lookup_discdb_hash", lambda _: DISCDB)
    disc = prepare.load_backup(settings, backup)
    assert (disc.title, disc.year) == ("Dune", 2021)
    assert [t.source_file for t in disc.main_titles] == ["b.mpls"]


def test_unknown_hash_offers_a_url(backup, settings, monkeypatch, answers):
    monkeypatch.setattr(prepare, "lookup_discdb_hash", lambda _: None)
    monkeypatch.setattr(
        prepare, "lookup_discdb_url", lambda url: DISCDB if url == "http://x" else None
    )
    answers("http://x")
    assert prepare.load_backup(settings, backup).title == "Dune"


def test_tmdb_names_the_disc_when_discdb_cannot(backup, settings, monkeypatch, answers):
    asked = []

    def _lookup(_, name, media_type):
        asked.append((name, media_type))
        return TitleMatch(1, "Dune", 2021)

    monkeypatch.setattr(prepare, "lookup_discdb_hash", lambda _: None)
    monkeypatch.setattr(prepare, "lookup_title", _lookup)
    answers("")
    disc = prepare.load_backup(settings, backup)
    assert (disc.title, disc.year) == ("Dune", 2021)
    assert asked == [("Dune", MediaType.MOVIE)]


def test_new_backup_replaces_a_partial_one(settings, insert_disc):
    insert_disc([])
    leftover = prepare.backup_path(settings.staging_dir) / "partial"
    leftover.mkdir(parents=True)
    backup = prepare.create_backup(settings, settings.staging_dir)
    assert not leftover.exists()
    assert (backup / "BDMV").is_dir()


def test_folder_that_is_not_a_backup_is_rejected(settings, tmp_path):
    with pytest.raises(FileNotFoundError, match="Invalid backup"):
        prepare.load_backup(settings, tmp_path)


def test_failed_backup_keeps_the_previous_one(backup, settings, insert_disc):
    # Regression: the old backup was deleted before the disc was even read
    insert_disc([], backup_fails=True)
    with pytest.raises(MakeMKVError, match="no readable disc in /dev/null"):
        prepare.create_backup(settings, settings.staging_dir)
    assert (backup / "BDMV" / "STREAM" / "00001.m2ts").exists()
    assert list(settings.staging_dir.iterdir()) == [backup]


def test_interrupted_backup_is_not_left_looking_complete(settings, insert_disc):
    insert_disc([])

    def _interrupt(_):
        raise KeyboardInterrupt

    with pytest.raises(KeyboardInterrupt):
        prepare.create_backup(settings, settings.staging_dir, _interrupt)
    assert list(settings.staging_dir.iterdir()) == []
