"""makemkvcon command building and robot-mode output parsing.

Formats are documented at https://www.makemkv.com/developers/usage.txt.
"""

import re
import shutil
from dataclasses import dataclass
from pathlib import Path
from typing import Final

from ripper.config.settings import Settings

MSG_TITLE_SAVE_FAILED: Final = 5003
MSG_BACKUP_FAILED: Final = 5080

# Message codes worth showing the user when an operation goes wrong.
ERROR_CODES: Final = frozenset(
    {
        2003,  # read error
        2019,  # write error
        MSG_TITLE_SAVE_FAILED,
        5010,  # failed to open disc
        5021,  # application version too old
        5055,  # evaluation period expired
        MSG_BACKUP_FAILED,
    }
)

_MAX_ERRORS_SHOWN: Final = 3
_MESSAGE_RE: Final = re.compile(r'^MSG:(\d+),\d+,\d+,"((?:[^"\\]|\\.)*)"')
_ESCAPE_RE: Final = re.compile(r"\\(.)")


class MakeMKVError(RuntimeError):
    """Raised when makemkvcon does not produce what was asked of it."""


class MakeMKVNotFoundError(MakeMKVError):
    """Raised when makemkvcon is not installed."""

    def __init__(self) -> None:
        super().__init__(
            "makemkvcon not found. Install MakeMKV: https://www.makemkv.com/download/"
        )


@dataclass(frozen=True, slots=True)
class RobotMessage:
    """A MSG line from makemkvcon robot output."""

    code: int
    text: str


def require_makemkv() -> None:
    """Raise MakeMKVNotFoundError unless makemkvcon is on PATH."""
    if not shutil.which("makemkvcon"):
        raise MakeMKVNotFoundError()


def device_source(settings: Settings) -> str:
    """Source argument for the physical drive."""
    return f"dev:{settings.device}"


def backup_source(backup_dir: Path) -> str:
    """Source argument for a BDMV backup directory."""
    return f"file:{backup_dir}"


def info_command(settings: Settings, source: str) -> list[str]:
    """Command that lists the titles in a source."""
    return ["makemkvcon", "-r", _min_length(settings), "info", source]


def mkv_command(
    settings: Settings, source: str, title: str, output_dir: Path
) -> list[str]:
    """Command that saves one title ID, or "all", as MKV."""
    return [
        "makemkvcon",
        "-r",
        "--progress=-same",
        _min_length(settings),
        "mkv",
        source,
        title,
        str(output_dir),
    ]


def backup_command(settings: Settings, output_dir: Path) -> list[str]:
    """Command that makes a decrypted backup of the disc in the drive."""
    return [
        "makemkvcon",
        "-r",
        "--progress=-same",
        "backup",
        "--decrypt",
        f"disc:{settings.device}",
        str(output_dir),
    ]


def _min_length(settings: Settings) -> str:
    """Length filter shared by scan and rip.

    makemkvcon numbers titles after dropping short ones, so scanning and
    ripping with different values makes the same ID mean different titles.
    """
    return f"--minlength={settings.min_extra_length}"


def parse_message(line: str) -> RobotMessage | None:
    """Parse a MSG line, or return None for any other line."""
    match = _MESSAGE_RE.match(line)
    if match is None:
        return None
    return RobotMessage(code=int(match.group(1)), text=unescape(match.group(2)))


def unescape(value: str) -> str:
    """Undo the backslash escaping used in robot-mode strings."""
    return _ESCAPE_RE.sub(r"\1", value)


def describe_errors(messages: list[RobotMessage]) -> str:
    """Summarize error messages for an exception, e.g. ': Failed to open disc'."""
    texts = list(dict.fromkeys(m.text for m in messages if m.code in ERROR_CODES))
    if not texts:
        return ""
    shown = "; ".join(texts[-_MAX_ERRORS_SHOWN:])
    return f": {shown}"
