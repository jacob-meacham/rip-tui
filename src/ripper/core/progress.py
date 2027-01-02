"""Progress updates parsed from makemkvcon robot output."""

import re
import time
from collections.abc import Callable
from dataclasses import dataclass
from typing import Final

from ripper.core.makemkv import unescape


@dataclass(frozen=True, slots=True)
class RipProgress:
    """Progress update from a rip operation."""

    label: str
    percent: float  # 0.0 - 100.0
    current_bytes: int = 0
    total_bytes: int = 0
    eta_seconds: int | None = None
    bytes_per_second: float | None = None


ProgressCallback = Callable[[RipProgress], None]

# PRGV:current,total,max - current is the sub-step, total the whole operation.
# These are bar units (max is a constant), not bytes.
_VALUES_RE: Final = re.compile(r"^PRGV:(\d+),(\d+),(\d+)")
# PRGT:code,id,"name" - a new overall operation started
_OPERATION_RE: Final = re.compile(r'^PRGT:(\d+),\d+,"(.*)"')
# PRGC:code,id,"name" - a new sub-step started
_STEP_RE: Final = re.compile(r'^PRGC:\d+,\d+,"(.*)"')

_SAVING_TITLES: Final = 5024  # PRGT code for "Saving all titles to MKV files"

_MIN_ETA_ELAPSED_SECONDS: Final = 2


class ProgressParser:
    """Turn makemkvcon output lines into RipProgress updates."""

    def __init__(self, label: str | None = None, expected_bytes: int = 0) -> None:
        """Create a parser.

        Args:
            label: Fixed display label. Defaults to makemkvcon's step name.
            expected_bytes: Output size from the scan, used to estimate bytes
                written and transfer rate. 0 when unknown.
        """
        self._fixed_label = label
        self._step = "Working"
        self._expected_bytes = expected_bytes
        self._saving = False
        self._percent = 0.0
        self._operation_start = time.monotonic()

    def parse_line(self, line: str) -> RipProgress | None:
        """Return an update if the line carries progress, else None."""
        if match := _OPERATION_RE.match(line):
            # Opening the source and saving are separate operations, each
            # running 0-100%. Restart the clock so the ETA covers only this one.
            self._saving = int(match.group(1)) == _SAVING_TITLES
            self._step = unescape(match.group(2))
            self._percent = 0.0
            self._operation_start = time.monotonic()
        elif match := _STEP_RE.match(line):
            self._step = unescape(match.group(1))
        elif match := _VALUES_RE.match(line):
            total, maximum = int(match.group(2)), int(match.group(3))
            self._percent = min(100.0, total / maximum * 100) if maximum else 0.0
        else:
            return None
        return self._snapshot()

    def _snapshot(self) -> RipProgress:
        elapsed = time.monotonic() - self._operation_start
        # Opening the source writes nothing, so it has no byte count to show.
        total_bytes = self._expected_bytes if self._saving else 0
        current_bytes = int(total_bytes * self._percent / 100)
        measurable = elapsed >= _MIN_ETA_ELAPSED_SECONDS and self._percent > 0
        return RipProgress(
            label=self._fixed_label or self._step,
            percent=self._percent,
            current_bytes=current_bytes,
            total_bytes=total_bytes,
            eta_seconds=(
                int(elapsed * (100 - self._percent) / self._percent)
                if measurable
                else None
            ),
            bytes_per_second=(
                current_bytes / elapsed if measurable and current_bytes else None
            ),
        )
