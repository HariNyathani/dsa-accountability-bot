"""Bounded backoff for read-only metadata sync jobs."""

from email.utils import parsedate_to_datetime
import time


def retry_delay(status: int, retry_after: str | None, attempt: int) -> float | None:
    if status not in (429, 502, 503, 504) or attempt >= 2:
        return None
    delay = 2 ** attempt
    if retry_after:
        try:
            floor = (int(retry_after) if retry_after.isdigit()
                     else parsedate_to_datetime(retry_after).timestamp() - time.time())
        except (ValueError, OverflowError, TypeError, OSError):
            return None
        if floor > 30:
            return None  # End this run rather than ignore a long cooldown.
        delay = max(delay, floor)
    return delay
