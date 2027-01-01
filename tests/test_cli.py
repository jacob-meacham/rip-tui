"""End-to-end CLI tests, using a fake makemkvcon."""

import pytest
from typer.testing import CliRunner

from ripper import cli
from ripper.cli import app
from ripper.config.settings import Settings

EPISODES = [("1.mpls", 1320, 40), ("2.mpls", 1310, 60), ("3.mpls", 1330, 50)]


@pytest.fixture
def rip(settings, monkeypatch):
    monkeypatch.setattr(cli, "_get_settings", lambda: settings)
    return lambda *args: CliRunner().invoke(app, list(args))


def _files(root) -> dict[str, str]:
    """Relative path -> the disc title it holds."""
    return {
        str(p.relative_to(root)): p.read_bytes().rstrip(b"\0").decode()
        for p in root.rglob("*.mkv")
    }


def test_movie_is_filed_correctly_when_a_short_title_precedes_it(
    rip, insert_disc, settings
):
    # Regression: scan and rip numbered titles differently if one was between
    # 30s and 120s long, and the movie was filed as an extra.
    insert_disc([("short.mpls", 60, 10), ("movie.mpls", 7200, 90), ("x.mpls", 300, 20)])
    result = rip("movie", "Dune: Part Two (2024)")
    assert result.exit_code == 0, result.output
    name = "Dune - Part Two (2024)"
    assert _files(settings.movies_dir) == {
        f"{name}/{name}.mkv": "movie.mpls",
        f"{name}/extras/TEST_DISC_t00.mkv": "short.mpls",
        f"{name}/extras/TEST_DISC_t02.mkv": "x.mpls",
    }
    assert list(settings.staging_dir.iterdir()) == []  # backup removed too


def test_no_extras_saves_only_the_largest_main_title(rip, insert_disc, settings):
    insert_disc([("commentary.mpls", 7200, 50), ("movie.mpls", 7200, 90)])
    assert rip("movie", "Dune (2021)", "--no-extras").exit_code == 0
    assert _files(settings.movies_dir) == {"Dune (2021)/Dune (2021).mkv": "movie.mpls"}


def test_second_disc_of_a_season_continues_numbering(rip, insert_disc, settings):
    # Regression: disc 2 restarted at E01 and overwrote disc 1
    insert_disc(EPISODES)
    assert rip("tv", "Scrubs", "1").exit_code == 0
    insert_disc([("4.mpls", 1320, 40), ("5.mpls", 1310, 60), ("6.mpls", 1330, 50)])
    assert rip("tv", "Scrubs", "1").exit_code == 0
    assert _files(settings.tv_dir) == {
        f"Scrubs/Season 1/Scrubs - S01E0{n}.mkv": f"{n}.mpls" for n in range(1, 7)
    }


def test_tv_extras_are_not_numbered_and_play_all_is_not_ripped(
    rip, insert_disc, settings
):
    insert_disc([("all.mpls", 3960, 150), *EPISODES, ("bonus.mpls", 200, 9)])
    assert rip("tv", "Scrubs", "1", "-e", "4").exit_code == 0
    assert _files(settings.tv_dir) == {
        "Scrubs/Season 1/Scrubs - S01E04.mkv": "1.mpls",
        "Scrubs/Season 1/Scrubs - S01E05.mkv": "2.mpls",
        "Scrubs/Season 1/Scrubs - S01E06.mkv": "3.mpls",
        "Scrubs/Season 1/extras/TEST_DISC_t04.mkv": "bonus.mpls",
    }


def test_movie_already_in_library_is_never_overwritten(rip, insert_disc, settings):
    existing = settings.movies_dir / "Dune (2021)" / "Dune (2021).mkv"
    existing.parent.mkdir(parents=True)
    existing.write_bytes(b"original")
    insert_disc([("movie.mpls", 7200, 90)])
    result = rip("movie", "Dune (2021)")
    assert result.exit_code == 1
    assert "Already in the library" in result.output
    assert "--backup" in result.output  # the long part need not be repeated
    assert existing.read_bytes() == b"original"


def test_existing_backup_works_without_a_disc_and_is_kept(
    rip, insert_disc, settings, tmp_path
):
    insert_disc([("movie.mpls", 7200, 90)], hang="backup")
    stream = tmp_path / "mine" / "BDMV" / "STREAM"
    stream.mkdir(parents=True)
    (stream / "1.m2ts").touch()
    result = rip("movie", "Dune (2021)", "--backup", str(tmp_path / "mine"))
    assert result.exit_code == 0, result.output
    assert (stream / "1.m2ts").exists()
    assert "Dune (2021)/Dune (2021).mkv" in _files(settings.movies_dir)


def test_unreadable_disc_gives_the_reason(rip, insert_disc):
    insert_disc([], unreadable=True)
    result = rip("info")
    assert result.exit_code == 1
    assert "Failed to open disc" in result.output


def test_multi_disc_keeps_parts_and_both_discs_extras(
    rip, insert_disc, settings, answers, monkeypatch
):
    insert_disc([("part1.mpls", 7200, 90), ("bonus1.mpls", 300, 10)])
    monkeypatch.setattr("ripper.tui.flows.eject_disc", lambda _: True)

    def _swap(*_, **__):
        insert_disc([("part2.mpls", 7200, 90), ("bonus2.mpls", 300, 10)])
        return True

    monkeypatch.setattr("ripper.tui.flows.wait_for_disc", _swap)
    # classify disc 1 extras, insert disc 2, classify disc 2 extras
    answers("", "", "")
    monkeypatch.setattr("ripper.cli.typer.echo", lambda *_, **__: None)
    from ripper.cli import multi

    multi("Gone (1939)", discs=2, no_merge=True)
    assert _files(settings.movies_dir) == {
        "Gone (1939)/Gone (1939)-part1.mkv": "part1.mpls",
        "Gone (1939)/Gone (1939)-part2.mkv": "part2.mpls",
        # both are called t01; neither may replace the other
        "Gone (1939)/extras/TEST_DISC_t01.mkv": "bonus1.mpls",
        "Gone (1939)/extras/TEST_DISC_t01 (2).mkv": "bonus2.mpls",
    }


def test_broken_config_stops_instead_of_using_defaults(monkeypatch, tmp_path):
    config = tmp_path / "bad.toml"
    config.write_text("[paths\nmovies_dir = ")
    monkeypatch.setattr(Settings, "CONFIG_PATH", config)
    result = CliRunner().invoke(app, ["info"])
    assert result.exit_code == 2
    assert str(config) in result.output
