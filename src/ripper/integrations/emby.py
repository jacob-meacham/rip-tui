"""Tell Emby to scan for new media.

Emby reads the library over SMB, where it gets no file change events for files
written by another machine. Without this, a rip only appears at the next
scheduled scan.
"""

import logging
import urllib.error
import urllib.request
from typing import Final

from ripper.config.settings import Settings

logger = logging.getLogger(__name__)

_TIMEOUT_SECONDS: Final = 10


def refresh_library(settings: Settings) -> bool:
    """Start an Emby library scan. Returns True if Emby accepted it.

    Does nothing when Emby is not configured. Failure is only a warning: the
    rip is already in the library and the next scheduled scan will find it.
    """
    if not settings.emby_url or not settings.emby_api_key:
        return False

    url = f"{settings.emby_url.rstrip('/')}/emby/Library/Refresh"
    # The key goes in a header, not the URL, to keep it out of proxy logs.
    request = urllib.request.Request(
        url,
        data=b"",
        headers={"X-Emby-Token": settings.emby_api_key},
        method="POST",
    )
    try:
        with urllib.request.urlopen(request, timeout=_TIMEOUT_SECONDS):
            pass
    except urllib.error.HTTPError as exc:
        logger.warning("Emby refused the library scan: HTTP %d", exc.code)
        return False
    except OSError as exc:
        logger.warning("Could not reach Emby at %s: %s", settings.emby_url, exc)
        return False
    logger.info("Emby library scan started")
    return True
