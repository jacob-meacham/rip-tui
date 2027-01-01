"""Tests for file organization into Emby structure."""

import stat
from pathlib import Path

import pytest

from ripper.core.disc import ExtraType
from ripper.core.organizer import (
    MovieFiles,
    guess_movie_files,
    organize_movie,
    organize_multi_disc,
    organize_tv,
    reorganize_staging,
)

NAME = "Test Movie (2024)"


def _mkv(path: Path, size: int = 10) -> Path:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_bytes(path.name.encode().ljust(size, b"\0"))
    return path


def _tree(root: Path) -> dict[str, str]:
    """Relative path -> original filename of every file under root."""
    return {
        str(p.relative_to(root)): p.read_bytes().rstrip(b"\0").decode()
        for p in root.rglob("*")
        if p.is_file()
    }


@pytest.fixture
def staging(settings) -> Path:
    return settings.staging_dir / NAME


@pytest.fixture
def mkvmerge(tmp_path, monkeypatch):
    """Put a fake mkvmerge on PATH that joins its inputs and exits as told."""

    def _install(exit_code: int) -> None:
        bin_dir = tmp_path / "mkvmerge-bin"
        bin_dir.mkdir()
        script = bin_dir / "mkvmerge"
        script.write_text(
            "#!/bin/sh\nout=$2; shift 2\n"
            'for f in "$@"; do [ "$f" = + ] || cat "$f" >> "$out"; done\n'
            f"echo mkvmerge says hi\nexit {exit_code}\n"
        )
        script.chmod(script.stat().st_mode | stat.S_IXUSR)
        monkeypatch.setenv("PATH", f"{bin_dir}:/usr/bin:/bin")

    return _install


class TestOrganizeMovie:
    def test_files_go_where_emby_expects(self, settings, staging):
        files = MovieFiles(
            main=_mkv(staging / "t00.mkv"),
            versions=[_mkv(staging / "t01.mkv"), _mkv(staging / "t02.mkv")],
            extras={
                _mkv(staging / "t03.mkv"): ExtraType.BEHIND_THE_SCENES,
                _mkv(staging / "t04.mkv"): ExtraType.TRAILERS,
            },
        )
        files.names = {
            staging / "t01.mkv": "Extended Cut",
            staging / "t02.mkv": "Test Movie",
            staging / "t03.mkv": 'Making Of: "The Movie"',
        }
        assert organize_movie(staging, NAME, files, settings) == (
            settings.movies_dir / NAME
        )
        assert _tree(settings.movies_dir / NAME) == {
            f"{NAME}.mkv": "t00.mkv",
            f"{NAME} - Extended Cut.mkv": "t01.mkv",
            f"{NAME} - Version 3.mkv": "t02.mkv",
            "behind the scenes/Making Of - -The Movie.mkv": "t03.mkv",
            "trailers/t04.mkv": "t04.mkv",
        }
        assert not staging.exists()

    def test_extras_with_the_same_name_are_all_kept(self, settings, staging):
        # Regression: the second replaced the first
        extras = {
            _mkv(staging / f"t0{n}.mkv"): ExtraType.FEATURETTES for n in (1, 2, 3)
        }
        files = MovieFiles(
            _mkv(staging / "t00.mkv"), [], extras, dict.fromkeys(extras, "Gallery")
        )
        organize_movie(staging, NAME, files, settings)
        assert _tree(settings.movies_dir / NAME / "featurettes") == {
            "Gallery.mkv": "t01.mkv",
            "Gallery (2).mkv": "t02.mkv",
            "Gallery (3).mkv": "t03.mkv",
        }

    def test_existing_movie_is_not_overwritten(self, settings, staging):
        existing = _mkv(settings.movies_dir / NAME / f"{NAME}.mkv")
        files = MovieFiles(_mkv(staging / "t00.mkv"))
        with pytest.raises(FileExistsError, match="not overwriting"):
            organize_movie(staging, NAME, files, settings)
        assert existing.read_bytes().startswith(NAME.encode())
        assert (staging / "t00.mkv").exists()

    def test_guess_takes_the_largest_and_classifies_the_rest(self, staging):
        small = _mkv(staging / "sub" / "Official Trailer.MKV", 20)
        large = _mkv(staging / "t01.mkv", 100)
        files = guess_movie_files(staging)
        assert files.main == large
        assert files.extras == {small: ExtraType.TRAILERS}


class TestOrganizeTV:
    def test_existing_show_and_season_folders_are_reused(self, settings, staging):
        (settings.tv_dir / "Scrubs (2001)" / "Season 1").mkdir(parents=True)
        episode, bonus = _mkv(staging / "t00.mkv"), _mkv(staging / "t01.mkv")
        organize_tv(
            staging,
            "Scrubs",
            1,
            {episode: 7},
            settings,
            extras={bonus: ExtraType.EXTRAS},
            names={bonus: "Bloopers"},
        )
        assert _tree(settings.tv_dir) == {
            "Scrubs (2001)/Season 1/Scrubs (2001) - S01E07.mkv": "t00.mkv",
            "Scrubs (2001)/Season 1/extras/Bloopers.mkv": "t01.mkv",
        }
        assert not staging.exists()

    def test_conflict_moves_nothing(self, settings, staging):
        season = settings.tv_dir / "Show" / "Season 1"
        _mkv(season / "Show - S01E02.mkv")
        episodes = {_mkv(staging / "t00.mkv"): 1, _mkv(staging / "t01.mkv"): 2}
        with pytest.raises(FileExistsError):
            organize_tv(staging, "Show", 1, episodes, settings)
        assert sorted(_tree(staging)) == ["t00.mkv", "t01.mkv"]
        assert len(_tree(season)) == 1


class TestOrganizeMultiDisc:
    def _organize(self, settings):
        dirs = [settings.staging_dir / f"{NAME}-disc{n}" for n in (1, 2)]
        discs = [MovieFiles(_mkv(d / f"{d.name}.mkv", 1)) for d in dirs]
        organize_multi_disc(dirs, discs, NAME, settings)
        assert not any(d.exists() for d in dirs)
        return _tree(settings.movies_dir / NAME)

    def test_merge_with_warnings_is_a_success(self, settings, mkvmerge):
        # Regression: exit code 1 was treated as failure
        mkvmerge(1)
        assert self._organize(settings) == {
            f"{NAME}.mkv": f"{NAME}-disc1.mkv{NAME}-disc2.mkv"
        }

    def test_failed_merge_falls_back_to_parts(self, settings, mkvmerge):
        mkvmerge(2)
        assert self._organize(settings) == {
            f"{NAME}-part1.mkv": f"{NAME}-disc1.mkv",
            f"{NAME}-part2.mkv": f"{NAME}-disc2.mkv",
        }


class TestReorganizeStaging:
    def test_each_kind_of_folder_is_organized(self, settings, mkvmerge):
        mkvmerge(0)
        root = settings.staging_dir
        _mkv(root / "Totoro (1988)" / "t00.mkv", 100)
        # Disc order, not size, decides episode order
        _mkv(root / "Seinfeld-S03" / "a_t00.mkv", 50)
        _mkv(root / "Seinfeld-S03" / "a_t01.mkv", 60)
        _mkv(root / "Arabia (1962)-disc1" / "a.mkv", 1)
        _mkv(root / "Arabia (1962)-disc2" / "b.mkv", 1)
        (root / "empty").mkdir()

        result = reorganize_staging(settings)

        assert result.errors == []
        assert [p.name for p in result.skipped] == ["empty"]
        assert _tree(settings.movies_dir) == {
            "Totoro (1988)/Totoro (1988).mkv": "t00.mkv",
            "Arabia (1962)/Arabia (1962).mkv": "a.mkvb.mkv",
        }
        assert _tree(settings.tv_dir) == {
            "Seinfeld/Season 3/Seinfeld - S03E01.mkv": "a_t00.mkv",
            "Seinfeld/Season 3/Seinfeld - S03E02.mkv": "a_t01.mkv",
        }

    def test_backups_are_left_alone(self, settings):
        # Regression: empty folders inside kept backups were deleted
        inside = settings.staging_dir / ".backup-disc1" / ".backup" / "BDMV" / "JAR"
        inside.mkdir(parents=True)
        assert reorganize_staging(settings).skipped == []
        assert inside.is_dir()

    def test_conflict_is_reported_and_the_rest_continue(self, settings):
        _mkv(settings.movies_dir / "A" / "A.mkv")
        _mkv(settings.staging_dir / "A" / "t00.mkv")
        _mkv(settings.staging_dir / "B" / "t00.mkv")
        result = reorganize_staging(settings)
        assert [path.name for path, _ in result.errors] == ["A"]
        assert [path.name for path in result.movies] == ["B"]

    def test_missing_root(self, settings, tmp_path):
        result = reorganize_staging(settings, staging_root=tmp_path / "missing")
        assert result.processed_count == 0
        assert result.errors == []
