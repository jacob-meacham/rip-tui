"""Optional JSONL trace of makemkvcon output, for debugging progress display.

Enable with RIPPER_PROGRESS_DEBUG=1; see `rip debug-progress` to summarize.
"""

import json
import logging
import os
import tempfile
import time
from collections import deque
from dataclasses import asdict, dataclass, field
from pathlib import Path
from typing import Final, TextIO

from ripper.core.progress import RipProgress

logger = logging.getLogger(__name__)

_ENABLED_ENV: Final = "RIPPER_PROGRESS_DEBUG"
_FILE_ENV: Final = "RIPPER_PROGRESS_DEBUG_FILE"
_FALSE_VALUES: Final = frozenset({"", "0", "false", "no", "off"})


class ProgressTrace:
    """Writes raw lines and the progress derived from them to a JSONL file."""

    def __init__(self, path: Path, stream: TextIO) -> None:
        self._path = path
        self._stream: TextIO | None = stream
        self._start_time = time.monotonic()

    @classmethod
    def from_environment(cls) -> "ProgressTrace | None":
        """Open a trace if enabled by the environment, else return None."""
        if os.getenv(_ENABLED_ENV, "").strip().lower() in _FALSE_VALUES:
            return None
        path = _trace_path()
        try:
            path.parent.mkdir(parents=True, exist_ok=True)
            stream = path.open("a", encoding="utf-8")
        except OSError as exc:
            logger.warning("Could not open progress trace %s: %s", path, exc)
            return None
        logger.warning("Progress debug trace enabled: %s", path)
        return cls(path, stream)

    def record(self, event: str, **payload: object) -> None:
        """Write one event. Tracing stops, with a warning, if a write fails."""
        if self._stream is None:
            return
        elapsed_ms = int((time.monotonic() - self._start_time) * 1000)
        row = {"event": event, "elapsed_ms": elapsed_ms, **payload}
        try:
            self._stream.write(json.dumps(row) + "\n")
            self._stream.flush()
        except OSError as exc:
            logger.warning("Progress trace write failed for %s: %s", self._path, exc)
            self._stream = None

    def record_progress(self, progress: RipProgress) -> None:
        """Write a parsed progress update."""
        self.record("progress", progress=asdict(progress))

    def close(self) -> None:
        """Close the trace file."""
        if self._stream is not None:
            self._stream.close()
            self._stream = None


@dataclass
class TraceSummary:
    """What a progress trace contains."""

    raw_lines: int = 0
    progress_updates: int = 0
    malformed_lines: int = 0
    raw_tail: list[str] = field(default_factory=list)
    final_progress: dict[str, object] | None = None
    exit_code: int | None = None


def summarize_progress_trace(trace_path: Path, tail_size: int = 15) -> TraceSummary:
    """Summarize a trace written by ProgressTrace."""
    summary = TraceSummary()
    raw_tail: deque[str] = deque(maxlen=tail_size)

    with trace_path.open("r", encoding="utf-8") as stream:
        for row in stream:
            if not row.strip():
                continue
            try:
                event = json.loads(row)
            except json.JSONDecodeError:
                summary.malformed_lines += 1
                continue
            match event.get("event"):
                case "raw_line":
                    summary.raw_lines += 1
                    raw_tail.append(str(event.get("line", "")))
                case "progress":
                    summary.progress_updates += 1
                    summary.final_progress = event.get("progress")
                case "process_exit":
                    summary.exit_code = event.get("return_code")

    summary.raw_tail = list(raw_tail)
    return summary


def _trace_path() -> Path:
    configured = os.getenv(_FILE_ENV, "").strip()
    if configured:
        return Path(configured).expanduser()
    timestamp = time.strftime("%Y%m%d-%H%M%S")
    name = f"ripper-progress-{timestamp}-{os.getpid()}.jsonl"
    return Path(tempfile.gettempdir()) / name
