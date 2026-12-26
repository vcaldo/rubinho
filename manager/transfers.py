"""Serialize desktop uploads. A consent change stops new requests, including retries."""
from dataclasses import dataclass
from http.client import HTTPException
from urllib.error import HTTPError

from manager import lap_upload


@dataclass(frozen=True)
class Result:
    tone: str
    message: str
    online: tuple = ()
    blocked: tuple = ()


def run(items, queued, permitted, notify, server=lap_upload.DEFAULT_SERVER):
    online, blocked = [], []
    uploaded = skipped = 0
    last_error = ""
    for index, (file, author) in enumerate(items, 1):
        reason = ""
        if not permitted():
            return Result("info", "Uploads paused. Saved files stay in your recordings.", tuple(online))
        notify(index, len(items), file.name)
        try:
            status, key = lap_upload.checked_upload(file, server, author, queued=queued, permitted=permitted)
        except HTTPError as error:
            error.close()
            lap_upload.LOG.warning("%s check HTTP %d", file.name, error.code)
            status = "retry" if error.code in (408, 429) or error.code >= 500 else "failed"
            reason = "The site is busy." if error.code == 429 else "The site could not check this recording."
        except (FileNotFoundError, PermissionError, ValueError, KeyError, TypeError, RecursionError,
                OverflowError, AttributeError, IndexError) as error:
            lap_upload.LOG.warning("%s cannot upload (%s)", file.name, type(error).__name__)
            reason = f"Check {file.name} and its attachments in Recordings."
            if str(error) == "Missing or invalid driver name":
                reason = "Set a fallback driver in Settings, then retry."
            status = "failed"
        except (OSError, HTTPException) as error:
            lap_upload.LOG.warning("%s connection failed (%s)", file.name, type(error).__name__)
            status = "retry"
        if status == "paused":
            continue
        if status == "retry":
            if not permitted():
                return Result("info", "Uploads paused. Local files are safe.", tuple(online))
            hint = "This item stays queued." if queued else "Run the upload again to resume."
            return Result("warn", f"{reason or 'Cannot reach the site. Check your connection.'} {hint}",
                          tuple(online), tuple(blocked))
        if status == "failed":
            blocked.append(file)
            last_error = reason or f"The site rejected {file.name}. Check its driver and attachments."
            continue
        online.append((file, key))
        uploaded += status == "uploaded"
        skipped += status == "skipped"
    if blocked:
        return Result("error", f"{len(blocked)} failed. {last_error} Local files are safe.",
                      tuple(online), tuple(blocked))
    return Result("good", f"{uploaded} uploaded  ·  {skipped} already online", tuple(online))
