"""Tests for the progress debug trace."""

from ripper.core.progress import RipProgress
from ripper.core.progress_debug import ProgressTrace, summarize_progress_trace


def test_trace_is_off_by_default():
    assert ProgressTrace.from_environment() is None


def test_trace_round_trips_into_a_summary(tmp_path, monkeypatch):
    path = tmp_path / "logs" / "trace.jsonl"
    monkeypatch.setenv("RIPPER_PROGRESS_DEBUG", "1")
    monkeypatch.setenv("RIPPER_PROGRESS_DEBUG_FILE", str(path))
    trace = ProgressTrace.from_environment()
    assert trace is not None
    for line in ("first", "second", "third"):
        trace.record("raw_line", line=line)
    trace.record_progress(RipProgress("Saving", 50.0))
    trace.record("process_exit", return_code=0)
    trace.close()
    with path.open("a") as stream:
        stream.write("{bad json\n")

    summary = summarize_progress_trace(path, tail_size=2)

    assert summary.raw_lines == 3
    assert summary.raw_tail == ["second", "third"]
    assert summary.progress_updates == 1
    assert summary.final_progress is not None
    assert summary.final_progress["percent"] == 50.0
    assert summary.exit_code == 0
    assert summary.malformed_lines == 1
