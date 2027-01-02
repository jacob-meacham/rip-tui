"""Tests for progress parsing."""

import pytest

from ripper.core.progress import ProgressParser

SAVING = 'PRGT:5024,0,"Saving all titles to MKV files"'


@pytest.fixture
def clock(monkeypatch):
    """Controllable time.monotonic()."""
    now = [100.0]
    monkeypatch.setattr("ripper.core.progress.time.monotonic", lambda: now[0])
    return now


def test_percent_is_overall_progress_not_the_sub_step():
    progress = ProgressParser().parse_line("PRGV:65536,16384,65536")
    assert progress is not None
    assert progress.percent == 25.0


def test_percent_is_zero_without_a_maximum():
    progress = ProgressParser().parse_line("PRGV:5,5,0")
    assert progress is not None
    assert progress.percent == 0.0


def test_bytes_and_rate_come_from_the_expected_size(clock):
    parser = ProgressParser(expected_bytes=1000)
    parser.parse_line(SAVING)
    clock[0] += 10
    progress = parser.parse_line("PRGV:0,50,100")
    assert progress is not None
    assert (progress.current_bytes, progress.total_bytes) == (500, 1000)
    assert progress.bytes_per_second == 50
    assert progress.eta_seconds == 10


def test_no_bytes_are_shown_while_opening_the_source():
    parser = ProgressParser(expected_bytes=1000)
    parser.parse_line('PRGT:3404,0,"Opening Blu-ray disc"')
    progress = parser.parse_line("PRGV:0,50,100")
    assert progress is not None
    assert (progress.current_bytes, progress.total_bytes) == (0, 0)


def test_eta_ignores_time_spent_in_earlier_operations(clock):
    parser = ProgressParser()
    parser.parse_line('PRGT:3404,0,"Opening Blu-ray disc"')
    clock[0] += 600
    parser.parse_line(SAVING)
    clock[0] += 10
    progress = parser.parse_line("PRGV:0,50,100")
    assert progress is not None
    assert progress.eta_seconds == 10


def test_label_follows_the_current_step_unless_fixed():
    line = 'PRGC:5017,0,"Saving to MKV file"'
    step = ProgressParser().parse_line(line)
    fixed = ProgressParser(label="[1/2] Dune").parse_line(line)
    assert step is not None and step.label == "Saving to MKV file"
    assert fixed is not None and fixed.label == "[1/2] Dune"


def test_other_lines_are_not_progress():
    assert ProgressParser().parse_line('MSG:1005,0,0,"x","x"') is None
