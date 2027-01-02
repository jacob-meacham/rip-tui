"""Scan a disc or backup with makemkvcon and parse the result."""

import hashlib
import logging
import re
import struct
import subprocess
from pathlib import Path
from typing import Final

from ripper.config.settings import Settings
from ripper.core.disc import DiscInfo, Title
from ripper.core.makemkv import (
    MakeMKVError,
    backup_source,
    describe_errors,
    device_source,
    info_command,
    parse_message,
    require_makemkv,
    unescape,
)

logger = logging.getLogger(__name__)

_SCAN_TIMEOUT_SECONDS: Final = 300

# TINFO attribute IDs (AP_ItemAttributeId in makemkvcon's apdefs.h)
_TITLE_ATTRIBUTES: Final = {
    2: "name",
    8: "chapters",
    9: "duration",
    10: "size_text",  # e.g. "32.1 GB"
    11: "size_bytes",
    16: "source_file",
    27: "output_file",
}
_TITLE_INFO_RE: Final = re.compile(r'^TINFO:(\d+),(\d+),\d+,"(.*)"')
_DISC_NAME_RE: Final = re.compile(r'^CINFO:2,\d+,"(.*)"')


def _parse_duration(duration_str: str) -> int:
    """Parse 'H:MM:SS' into total seconds."""
    parts = duration_str.split(":")
    if len(parts) == 3:
        return int(parts[0]) * 3600 + int(parts[1]) * 60 + int(parts[2])
    if len(parts) == 2:
        return int(parts[0]) * 60 + int(parts[1])
    return 0


def _parse_raw_byte_count(size_str: str) -> int:
    """Parse a byte count from makemkvcon output.

    Handles both raw numeric strings ("34474836992") and
    formatted sizes ("32.1 GB", "500 MB").
    """
    s = size_str.strip()
    upper = s.upper()
    multipliers = {"GB": 1_073_741_824, "MB": 1_048_576, "KB": 1024}
    for suffix, mult in multipliers.items():
        if upper.endswith(suffix):
            num_part = s[: -len(suffix)].strip()
            try:
                return int(float(num_part) * mult)
            except ValueError:
                return 0
    cleaned = "".join(c for c in s if c.isdigit())
    return int(cleaned) if cleaned else 0


def scan_disc(settings: Settings, backup_dir: Path | None = None) -> DiscInfo:
    """Scan the disc (or a backup directory) and return structured info.

    Args:
        settings: App settings.
        backup_dir: If provided, scan from this BDMV backup directory
            instead of the physical disc drive.

    Raises:
        MakeMKVNotFoundError: If makemkvcon is not installed.
        MakeMKVError: If the scan fails or finds no titles.
    """
    require_makemkv()
    source = backup_source(backup_dir) if backup_dir else device_source(settings)
    logger.info("Scanning %s...", source)

    try:
        result = subprocess.run(
            info_command(settings, source),
            capture_output=True,
            text=True,
            errors="replace",
            timeout=_SCAN_TIMEOUT_SECONDS,
        )
    except subprocess.TimeoutExpired as exc:
        raise MakeMKVError(
            f"Scan of {source} timed out after {_SCAN_TIMEOUT_SECONDS}s"
        ) from exc

    if result.returncode != 0 and not result.stdout:
        raise MakeMKVError(f"makemkvcon failed: {result.stderr.strip()}")

    return _parse_makemkv_output(result.stdout, settings)


def _compute_content_hash(hsh_sizes: list[int]) -> str:
    """Compute TheDiscDB ContentHash from M2TS file sizes.

    MD5 over each size as little-endian int64.
    Returns 32-char uppercase hex string, or empty string if no sizes.
    """
    if not hsh_sizes:
        return ""
    md5 = hashlib.md5()
    for size in hsh_sizes:
        md5.update(struct.pack("<q", size))
    return md5.hexdigest().upper()


def compute_hash_from_backup(backup_dir: Path) -> str | None:
    """Compute TheDiscDB ContentHash from a backup's M2TS files.

    Reads file sizes from BDMV/STREAM/*.m2ts, sorted alphabetically,
    and computes MD5 of sizes as little-endian int64.
    """
    stream_dir = backup_dir / "BDMV" / "STREAM"
    if not stream_dir.is_dir():
        logger.warning("No BDMV/STREAM directory in %s", backup_dir)
        return None

    m2ts_files = sorted(stream_dir.glob("*.m2ts"))
    if not m2ts_files:
        logger.warning("No M2TS files in %s", stream_dir)
        return None

    sizes = [f.stat().st_size for f in m2ts_files]
    content_hash = _compute_content_hash(sizes)

    logger.info(
        "Content hash from %d M2TS files: %s",
        len(sizes),
        content_hash,
    )
    return content_hash or None


def _parse_makemkv_output(raw: str, settings: Settings) -> DiscInfo:
    """Parse raw makemkvcon output into DiscInfo."""
    disc_name = "UNKNOWN_DISC"
    attributes: dict[int, dict[str, str]] = {}
    lines = raw.splitlines()

    for line in lines:
        if match := _DISC_NAME_RE.match(line):
            disc_name = unescape(match.group(1))
        elif match := _TITLE_INFO_RE.match(line):
            title_id, code, value = match.groups()
            key = _TITLE_ATTRIBUTES.get(int(code))
            if key:
                attributes.setdefault(int(title_id), {})[key] = unescape(value)

    titles = [
        _build_title(title_id, data, settings)
        for title_id, data in sorted(attributes.items())
    ]
    titles = [t for t in titles if t.duration_seconds >= settings.min_extra_length]
    if not titles:
        messages = [m for line in lines if (m := parse_message(line))]
        raise MakeMKVError(
            f"No rippable titles found on disc{describe_errors(messages)}"
        )

    logger.info("Found %d title(s) on disc '%s'", len(titles), disc_name)
    return DiscInfo(name=disc_name, device=settings.device, titles=titles)


def _build_title(title_id: int, data: dict[str, str], settings: Settings) -> Title:
    """Build a Title from its TINFO attributes."""
    duration = _parse_duration(data.get("duration", ""))
    size = data.get("size_bytes") or data.get("size_text", "")
    return Title(
        id=title_id,
        name=data.get("name", f"Title {title_id}"),
        duration_seconds=duration,
        size_bytes=_parse_raw_byte_count(size),
        chapter_count=int(data.get("chapters", "0")),
        source_file=data.get("source_file", ""),
        output_file=data.get("output_file", ""),
        is_main_feature=duration >= settings.min_main_length,
    )
