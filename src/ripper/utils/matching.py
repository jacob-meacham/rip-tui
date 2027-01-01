"""Match MKV files to the disc titles they came from."""

import re
from pathlib import Path
from typing import Final

from ripper.core.disc import Title

# makemkvcon names files "<disc name>_t03.mkv"; also accept "title03", "title_3"
_TITLE_ID_RE: Final = re.compile(r"(?<![a-z0-9])t(?:itle)?_?(\d+)(?!\d)", re.IGNORECASE)


def title_id_from_filename(mkv: Path) -> int | None:
    """Extract the title ID makemkvcon put in a filename.

    Uses the last match, because the disc name comes first ("T2_t00").
    """
    matches = _TITLE_ID_RE.findall(mkv.stem)
    return int(matches[-1]) if matches else None


def find_title_for_mkv(mkv: Path, titles: list[Title]) -> Title | None:
    """Find the title an MKV came from.

    Prefers the exact output name reported by the scan, then the title ID
    in the filename.
    """
    for title in titles:
        if title.output_file and title.output_file == mkv.name:
            return title
    title_id = title_id_from_filename(mkv)
    return next((t for t in titles if t.id == title_id), None)


def disc_order(mkv: Path) -> tuple[int, str]:
    """Sort key that puts MKV files in the order of their titles on disc."""
    title_id = title_id_from_filename(mkv)
    return (title_id if title_id is not None else -1, mkv.name)
