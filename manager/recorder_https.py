"""Retry Rubinho HTTPS requests with Windows certificate validation."""
import logging
import os
import ssl
import subprocess
import tempfile
from pathlib import Path
from urllib.error import HTTPError, URLError
from urllib.request import Request

LOG = logging.getLogger("rubinho")
WINDOWS = os.name == "nt"
EXIT_GRACE = 5  # seconds for curl to exit after its own timeout


def open_verified(opener, request, timeout, limit):
    """Retry only certificate failures during connection, never ambiguous writes."""
    try:
        return opener(request, timeout=timeout)
    except (URLError, ssl.SSLCertVerificationError) as error:
        reason = getattr(error, "reason", None) if isinstance(error, URLError) else error
        req = Request(request) if isinstance(request, str) else request
        if (not WINDOWS or not isinstance(reason, ssl.SSLCertVerificationError)
                or not req.full_url.startswith("https://rubinho.dibre.fun/")):
            raise
        LOG.warning("%s certificate check failed. Retrying with Windows curl", req.get_method())
    try:
        return windows_request(req, timeout, limit)
    except (OSError, ValueError) as error:
        LOG.error("Windows curl failed: %s", type(error).__name__)
        raise


def windows_request(req, timeout, limit):
    binary = Path(os.environ["SystemRoot"]) / "System32" / "curl.exe"
    # Ignore user curl settings, including redirects and disabled certificate checks.
    command = [str(binary), "--disable", "--silent", "--show-error", "--globoff",
               "--proto", "=https", "--max-time", str(timeout), "--max-filesize", str(limit),
               "--write-out", "%{http_code}"]
    if req.data is not None:
        for name in ("Content-type", "Content-encoding", "X-author", "X-rubinho-photo"):
            if req.has_header(name):
                command.extend(["--header", f"{name}: {req.get_header(name)}"])
        command.extend(["--data-binary", "@-"])
    command.extend(["--url", req.full_url])
    # Keep binary downloads out of memory and the upload out of the command line.
    stream = tempfile.TemporaryFile()
    try:
        result = subprocess.run(command, input=req.data, stdout=stream, stderr=subprocess.PIPE,
                                timeout=timeout + EXIT_GRACE,
                                creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0))
        if result.returncode:
            detail = result.stderr.decode(errors="replace").strip()[:500]
            raise URLError(f"curl exit {result.returncode}: {detail}")
        size = stream.seek(-3, os.SEEK_END)
        status = int(stream.read(3))
        LOG.info("Windows curl %s HTTP %d", req.get_method(), status)
        if not 200 <= status < 300:
            raise HTTPError(req.full_url, status, "Windows curl HTTP response", {}, None)
        if size > limit:
            raise ValueError("Oversized response")
        stream.truncate(size)
        stream.seek(0)
        return stream
    except subprocess.TimeoutExpired as error:
        stream.close()
        raise TimeoutError("Windows curl timed out") from error
    except BaseException:
        stream.close()
        raise
