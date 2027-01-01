"""End-to-end batch mode tests, using a fake makemkvcon."""

import pytest

from ripper.core.disc import DiscInfo
from ripper.core.makemkv import MakeMKVError
from ripper.tui import batch
from ripper.tui.jobs import plan_movie


@pytest.fixture
def session(settings, insert_disc, monkeypatch):
    """Run a batch: each disc is (title, source) and its rip is auto-confirmed."""
    monkeypatch.setattr(batch, "eject_disc", lambda _: True)

    def _run(discs: list[str], choose=None) -> None:
        queue = list(discs)

        def _load() -> None:
            source = queue.pop(0)
            insert_disc([(f"{source}.mpls", 7200, 90)], name=source)

        def _wait_for_disc(*_):
            _load()
            return True

        _load()
        monkeypatch.setattr(batch, "wait_for_disc", _wait_for_disc)
        monkeypatch.setattr(batch, "ask", lambda _: "" if queue else "done")
        monkeypatch.setattr(
            batch, "choose_job", choose or (lambda _, d: plan_movie(d, d.name))
        )
        monkeypatch.setattr(batch, "ask_yes_no", lambda *_, **__: False)
        batch.run_batch(settings)

    return _run


def _movies(settings) -> set[str]:
    return {p.stem for p in settings.movies_dir.rglob("*.mkv")}


def test_every_disc_ends_up_in_the_library(session, settings):
    session(["A", "B", "C"])
    assert _movies(settings) == {"A", "B", "C"}


def test_backups_kept_from_an_earlier_run_are_not_replaced(session, settings):
    kept = settings.staging_dir / ".backup-disc1" / "precious"
    kept.mkdir(parents=True)
    session(["A"])
    assert kept.exists()
    assert (settings.staging_dir / ".backup-disc2").exists()


def test_one_failed_remux_does_not_stop_the_others(session, settings, monkeypatch):
    real = batch.remux_job

    def _remux(settings, job, *args):
        if job.name == "A":
            raise MakeMKVError("disc rot")
        return real(settings, job, *args)

    monkeypatch.setattr(batch, "remux_job", _remux)
    session(["A", "B"])
    assert _movies(settings) == {"B"}


def test_ctrl_c_drops_the_current_disc_but_not_the_background_one(
    session, settings, monkeypatch
):
    def _choose(_, disc_info: DiscInfo):
        if disc_info.name == "B":
            raise KeyboardInterrupt
        return plan_movie(disc_info, disc_info.name)

    monkeypatch.setattr(batch, "show_menu", lambda *_: 0)  # continue
    session(["A", "B", "C"], choose=_choose)
    assert _movies(settings) == {"A", "C"}


def test_taken_destination_asks_again_rather_than_losing_the_backup(session, settings):
    existing = settings.movies_dir / "A" / "A.mkv"
    existing.parent.mkdir(parents=True)
    existing.write_bytes(b"original")
    names = iter(["A", "A2"])
    session(["A"], choose=lambda _, d: plan_movie(d, next(names)))
    assert _movies(settings) == {"A", "A2"}
    assert existing.read_bytes() == b"original"
