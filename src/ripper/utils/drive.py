"""Drive detection and control utilities."""

import fcntl
import logging
import os
import subprocess
import time
from typing import Final

logger = logging.getLogger(__name__)

# From <linux/cdrom.h>
_CDROM_DRIVE_STATUS: Final = 0x5326
_CDSL_CURRENT: Final = 0x7FFFFFFF
_CDS_DISC_OK: Final = 4

_POLL_SECONDS: Final = 2


def check_drive(device: str) -> bool:
    """Return True if the drive has a readable disc in it.

    Asks the kernel directly. Inside an LXC there is no udev database, so
    `udevadm info` cannot report media there.
    """
    try:
        drive_fd = os.open(device, os.O_RDONLY | os.O_NONBLOCK)
    except OSError as exc:
        logger.debug("Could not open %s: %s", device, exc)
        return False
    try:
        status = fcntl.ioctl(drive_fd, _CDROM_DRIVE_STATUS, _CDSL_CURRENT)
    except OSError as exc:
        logger.debug("Drive status failed for %s: %s", device, exc)
        return False
    finally:
        os.close(drive_fd)
    return status == _CDS_DISC_OK


def eject_disc(device: str) -> bool:
    """Eject the disc from the drive. Returns True if eject succeeded."""
    try:
        result = subprocess.run(
            ["eject", device],
            capture_output=True,
            text=True,
            timeout=30,
        )
    except (subprocess.TimeoutExpired, FileNotFoundError) as exc:
        logger.warning("Eject failed for %s: %s", device, exc)
        return False
    if result.returncode != 0:
        logger.warning("Eject failed for %s: %s", device, result.stderr.strip())
        return False
    logger.info("Disc ejected from %s", device)
    return True


def wait_for_disc(device: str, timeout_seconds: int = 60) -> bool:
    """Wait for a disc to be inserted and ready. Returns False on timeout."""
    deadline = time.monotonic() + timeout_seconds
    while time.monotonic() < deadline:
        if check_drive(device):
            return True
        time.sleep(_POLL_SECONDS)
    return False
