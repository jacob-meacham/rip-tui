"""Tests for running makemkvcon, against a fake with real process handling."""

import threading
import time

import pytest

from ripper.core.disc import Title
from ripper.core.makemkv import MakeMKVError, MakeMKVNotFoundError
from ripper.core.ripper import (
    RipCancelledError,
    backup_disc,
    cancel_all_rips,
    remux_from_backup,
)


def _title(number: int, main: bool = False) -> Title:
    return Title(number, f"Title {number}", 600, 100, 1, is_main_feature=main)


@pytest.fixture
def out(tmp_path):
    return tmp_path / "out"


def test_remux_returns_only_the_files_it_created(insert_disc, settings, out, tmp_path):
    insert_disc([("a.mpls", 600, 100), ("b.mpls", 600, 200)])
    out.mkdir()
    (out / "unrelated.mkv").write_bytes(b"old")

    created = remux_from_backup(tmp_path, [_title(1)], out, settings)

    assert [p.name for p in created] == ["TEST_DISC_t01.mkv"]
    assert created[0].read_bytes().startswith(b"b.mpls")


def test_progress_is_reported_with_position_and_name(
    insert_disc, settings, out, tmp_path
):
    insert_disc([("a.mpls", 600, 100), ("b.mpls", 600, 100)])
    updates = []
    remux_from_backup(tmp_path, [_title(0), _title(1)], out, settings, updates.append)
    assert updates[-1].label == "[2/2] Title 1"
    assert updates[-1].percent == 50.0


def test_damaged_extra_is_skipped_and_its_partial_file_removed(
    insert_disc, settings, out, tmp_path, caplog
):
    bad = {"source": "b.mpls", "seconds": 600, "size": 100, "fails": True}
    insert_disc([("a.mpls", 600, 100), bad])

    created = remux_from_backup(tmp_path, [_title(0), _title(1)], out, settings)

    assert [p.name for p in created] == ["TEST_DISC_t00.mkv"]
    assert list(out.iterdir()) == created
    assert "Failed to save title 1" in caplog.text


def test_damaged_main_feature_fails_the_rip_despite_exit_code_zero(
    insert_disc, settings, out, tmp_path
):
    bad = {"source": "a.mpls", "seconds": 600, "size": 100, "fails": True}
    insert_disc([bad, ("b.mpls", 600, 100)])
    with pytest.raises(MakeMKVError, match="Failed to save title 0"):
        remux_from_backup(tmp_path, [_title(0, main=True), _title(1)], out, settings)


def test_backup_reported_as_failed_is_not_accepted(insert_disc, settings, out):
    insert_disc([], backup_fails=True)
    with pytest.raises(MakeMKVError, match="Backup failed"):
        backup_disc(out, settings)


def test_successful_backup_has_streams(insert_disc, settings, out):
    insert_disc([])
    backup_disc(out, settings)
    assert (out / "BDMV" / "STREAM" / "00001.m2ts").exists()


def test_missing_makemkvcon_is_explained(settings, out, monkeypatch):
    monkeypatch.setenv("PATH", "/nonexistent")
    with pytest.raises(MakeMKVNotFoundError, match="Install MakeMKV"):
        backup_disc(out, settings)


def test_cancel_from_another_thread_stops_the_process(insert_disc, settings, out):
    insert_disc([], hang="backup")
    started = threading.Event()
    timer = threading.Thread(target=lambda: (started.wait(10), cancel_all_rips()))
    timer.start()
    begin = time.monotonic()
    with pytest.raises(RipCancelledError):
        backup_disc(out, settings, on_progress=lambda _: started.set())
    timer.join()
    assert time.monotonic() - begin < 10


def test_ctrl_c_stops_the_process(insert_disc, settings, out, monkeypatch):
    insert_disc([], hang="backup")
    spawned = []
    from ripper.core import ripper

    real_spawn = ripper._spawn

    def _spawn(command):
        process, fd = real_spawn(command)
        spawned.append(process)
        return process, fd

    def _interrupt(_):
        raise KeyboardInterrupt

    monkeypatch.setattr(ripper, "_spawn", _spawn)
    with pytest.raises(KeyboardInterrupt):
        backup_disc(out, settings, on_progress=_interrupt)
    assert spawned[0].poll() is not None


def test_interrupted_title_leaves_no_partial_file(insert_disc, settings, out, tmp_path):
    # Regression: the partial file could later be organized as a finished movie
    insert_disc([("a.mpls", 600, 100), ("b.mpls", 600, 100)])

    def _interrupt_second(progress):
        if progress.label.startswith("[2/2]"):
            raise KeyboardInterrupt

    with pytest.raises(KeyboardInterrupt):
        remux_from_backup(
            tmp_path, [_title(0), _title(1)], out, settings, _interrupt_second
        )
    assert [p.name for p in out.iterdir()] == ["TEST_DISC_t00.mkv"]
