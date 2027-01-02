"""Run makemkvcon backup and remux operations, with progress and cancellation."""

import logging
import os
import subprocess
import threading
from pathlib import Path
from typing import Final, TextIO

from ripper.config.settings import Settings
from ripper.core.disc import Title
from ripper.core.makemkv import (
    ERROR_CODES,
    MSG_BACKUP_FAILED,
    MSG_TITLE_SAVE_FAILED,
    MakeMKVError,
    RobotMessage,
    backup_command,
    backup_source,
    describe_errors,
    mkv_command,
    parse_message,
    require_makemkv,
)
from ripper.core.progress import ProgressCallback, ProgressParser
from ripper.core.progress_debug import ProgressTrace

logger = logging.getLogger(__name__)

_TERMINATE_TIMEOUT_SECONDS: Final = 5


class RipCancelledError(Exception):
    """Raised when a rip is cancelled by the user."""


class _ProcessRegistry:
    """Running makemkvcon processes, so another thread can cancel them."""

    def __init__(self) -> None:
        self._lock = threading.Lock()
        self._processes: dict[int, subprocess.Popen[bytes]] = {}
        self._cancelled: set[int] = set()

    def add(self, process: subprocess.Popen[bytes]) -> None:
        with self._lock:
            self._processes[process.pid] = process

    def remove(self, process: subprocess.Popen[bytes]) -> bool:
        """Forget a process. Returns True if it had been cancelled."""
        with self._lock:
            self._processes.pop(process.pid, None)
            was_cancelled = process.pid in self._cancelled
            self._cancelled.discard(process.pid)
            return was_cancelled

    def cancel_all(self) -> None:
        with self._lock:
            running = list(self._processes.values())
            self._cancelled.update(process.pid for process in running)
        for process in running:
            _terminate(process)


_registry: Final = _ProcessRegistry()


def cancel_all_rips() -> None:
    """Stop every running makemkvcon process."""
    _registry.cancel_all()


def backup_disc(
    output_dir: Path,
    settings: Settings,
    on_progress: ProgressCallback | None = None,
) -> None:
    """Backup the entire disc to a decrypted BDMV structure in output_dir."""
    output_dir.mkdir(parents=True, exist_ok=True)
    logger.info("Backing up disc to %s", output_dir)
    messages = _run_makemkv(backup_command(settings, output_dir), on_progress)

    # makemkvcon can exit 0 after a failed backup, leaving a partial tree.
    failed = any(m.code == MSG_BACKUP_FAILED for m in messages)
    if failed or not backup_is_valid(output_dir):
        raise MakeMKVError(f"Disc backup failed{describe_errors(messages)}")


def backup_is_valid(backup_dir: Path) -> bool:
    """Check if a backup directory has BDMV/STREAM with M2TS files."""
    stream_dir = backup_dir / "BDMV" / "STREAM"
    return stream_dir.is_dir() and any(stream_dir.glob("*.m2ts"))


def remux_from_backup(
    backup_dir: Path,
    titles: list[Title],
    output_dir: Path,
    settings: Settings,
    on_progress: ProgressCallback | None = None,
) -> list[Path]:
    """Remux titles from a backup to MKV files, returning the files created.

    A damaged extra is logged and skipped so it cannot cost the whole disc.

    Raises:
        MakeMKVError: If a main feature, or every title, could not be saved.
    """
    output_dir.mkdir(parents=True, exist_ok=True)
    created: list[Path] = []
    for index, title in enumerate(titles, 1):
        label = f"[{index}/{len(titles)}] {title.display_name}"
        try:
            created.extend(
                _remux_title(
                    backup_dir, title, output_dir, settings, on_progress, label
                )
            )
        except MakeMKVError as exc:
            if title.is_main_feature:
                raise
            logger.warning("Skipping title: %s", exc)

    if not created:
        raise MakeMKVError(f"No titles could be saved from {backup_dir}")
    logger.info("Remux complete: %d file(s)", len(created))
    return created


def _remux_title(
    backup_dir: Path,
    title: Title,
    output_dir: Path,
    settings: Settings,
    on_progress: ProgressCallback | None,
    label: str,
) -> set[Path]:
    """Remux one title, returning the files it created."""
    existing = set(output_dir.glob("*.mkv"))
    try:
        messages = _run_makemkv(
            mkv_command(settings, backup_source(backup_dir), str(title.id), output_dir),
            on_progress,
            label=label,
            expected_bytes=title.size_bytes,
        )
    except BaseException:
        # Includes Ctrl+C. A partial file looks like a finished rip later on.
        for partial in set(output_dir.glob("*.mkv")) - existing:
            partial.unlink()
        raise
    created = set(output_dir.glob("*.mkv")) - existing

    # makemkvcon can exit 0 after failing to save, so judge by the result.
    if any(m.code == MSG_TITLE_SAVE_FAILED for m in messages):
        for partial in created:
            partial.unlink()
        created = set()
    if not created:
        raise MakeMKVError(
            f"Could not save title {title.id} ({title.display_name})"
            f"{describe_errors(messages)}"
        )
    return created


def _run_makemkv(
    command: list[str],
    on_progress: ProgressCallback | None,
    label: str | None = None,
    expected_bytes: int = 0,
) -> list[RobotMessage]:
    """Run makemkvcon, reporting progress. Returns any error messages it printed."""
    require_makemkv()
    parser = ProgressParser(label, expected_bytes)
    trace = ProgressTrace.from_environment()
    errors: list[RobotMessage] = []

    process, output_fd = _spawn(command)
    _registry.add(process)
    try:
        with open(output_fd, encoding="utf-8", errors="replace") as output:
            while line := _read_line(output):
                line = line.strip()
                if trace:
                    trace.record("raw_line", line=line)
                message = parse_message(line)
                if message and message.code in ERROR_CODES:
                    logger.debug("makemkvcon %d: %s", message.code, message.text)
                    errors.append(message)
                progress = parser.parse_line(line)
                if progress and on_progress:
                    on_progress(progress)
                if progress and trace:
                    trace.record_progress(progress)
        return_code = process.wait()
        if trace:
            trace.record("process_exit", return_code=return_code)
    finally:
        # Covers Ctrl+C: the child has its own session, so it never sees SIGINT.
        _terminate(process)
        was_cancelled = _registry.remove(process)
        if trace:
            trace.close()

    if was_cancelled:
        raise RipCancelledError("Rip cancelled by user")
    if return_code != 0:
        raise MakeMKVError(
            f"makemkvcon exited with code {return_code}{describe_errors(errors)}"
        )
    return errors


def _spawn(command: list[str]) -> tuple[subprocess.Popen[bytes], int]:
    """Start makemkvcon on a pseudo-TTY so its output is line-buffered.

    It gets its own session so Ctrl+C in the terminal does not also kill a
    remux running in the background.
    """
    master_fd, slave_fd = os.openpty()
    try:
        process = subprocess.Popen(
            command,
            stdin=subprocess.DEVNULL,
            stdout=slave_fd,
            stderr=slave_fd,
            start_new_session=True,
        )
    except OSError:
        os.close(master_fd)
        raise
    finally:
        os.close(slave_fd)
    return process, master_fd


def _read_line(output: TextIO) -> str:
    """Read a line, treating the EIO a PTY gives on close as end of file."""
    try:
        return output.readline()
    except OSError:
        return ""


def _terminate(process: subprocess.Popen[bytes]) -> None:
    """Stop a process if it is still running."""
    if process.poll() is not None:
        return
    process.terminate()
    try:
        process.wait(timeout=_TERMINATE_TIMEOUT_SECONDS)
    except subprocess.TimeoutExpired:
        process.kill()
        process.wait()
