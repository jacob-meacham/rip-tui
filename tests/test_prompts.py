"""Tests for planning a rip from prompts."""

import pytest

from ripper.core.disc import DiscInfo, MediaType, Title
from ripper.tui import prompts
from ripper.tui.jobs import RipMode


@pytest.fixture
def disc() -> DiscInfo:
    titles = [Title(i, f"T{i}", 1300, 10, 1) for i in range(3)]
    return DiscInfo("SCRUBS", "", titles, media_type=MediaType.TV_SHOW)


def _menu(monkeypatch, *modes):
    queue = list(modes)
    monkeypatch.setattr(prompts, "_show_main_menu", lambda: queue.pop(0))


def test_viewing_info_returns_to_the_menu(monkeypatch, settings, disc):
    _menu(monkeypatch, "info", None)
    assert prompts.choose_job(settings, disc) is None


def test_backing_out_of_a_prompt_returns_to_the_menu(
    monkeypatch, settings, disc, answers
):
    _menu(monkeypatch, RipMode.FULL, None)
    shown = answers("b")
    assert prompts.choose_job(settings, disc) is None
    assert len(shown) == 1


def test_tv_job_from_answers(monkeypatch, settings, disc, answers):
    _menu(monkeypatch, RipMode.TV)
    shown = answers("Scrubs: Uncut", "2", "x", "4", "y")
    job = prompts.choose_job(settings, disc)
    assert job is not None
    assert (job.name, job.season) == ("Scrubs - Uncut", 2)
    assert job.episodes == {0: 4, 1: 5, 2: 6}
    assert "[1]" in shown[2]  # next episode missing from the library


def test_main_feature_mode_without_one_explains_and_returns(
    monkeypatch, settings, disc, answers, capsys
):
    _menu(monkeypatch, RipMode.MAIN, None)
    answers("Movie (2000)")
    assert prompts.choose_job(settings, disc) is None
    assert "No main feature" in capsys.readouterr().out
