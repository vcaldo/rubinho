"""Signed Windows recorder releases. Downloads never replace a running recorder."""
import hashlib
import json
import os
import re
import subprocess
import sys
import tempfile
from pathlib import Path
from urllib.request import urlopen

from manager.recorder_https import open_verified

VERSION = "1.6.2"
BASE = "https://rubinho.dibre.fun/downloads/"
APP = "Rubinho Lap Recorder.exe"
FLAG = "auto-update.enabled"
LIMIT = 128 * 1024**2  # maximum executable size in bytes
TIMEOUT = 25  # seconds per network operation
INTERVAL = 6 * 60 * 60 * 1000  # milliseconds between automatic checks
PUBLIC_KEY = "BgIAAACkAABSU0ExAAwAAAEAAQAFUqh4QUhp5JhW24T/GqhML03Waoae8K9Cp2OuPeH7VNwWtj+Cv8giSuu77sgomzlEZxrITROwjFcw2OoVI9NrZ3CAiCCu51jH/XW1l4F7WpHSQmmipRhN/u4pWDruIyxCBhFBkZsVCasuZdEfq2qf2GAoVUEcTL495Ao9cZcbN40Qicy9B+rZyPiy6F+Mc8uRKNpET3SV0Ug+sNDFfGjPsXMkcOKurd+szMhwI7GiGouOtisISAG5QwvHy9NHFaW+oYBE0Lu8uTKsYHwNsqEkQq0ngTbBDob7Tmc+famqAV4oZCdAhpcRHRicr7WJyArk+Udfk7BHMTuQoJ95OZKBz82gj4S3Wmsr0nheIT5sTMXOKYPD9yeuP/n2fce391kjxPp7/uf0VIclYu2rkv7j7zUcoC+JS/nsnXYpdFGrAFzEaXDLVBxgPsFq/MpbreAeSRcYCnXvxJbhV5vv13VrPCo/StS7YeP4RcDNdsiX690dirxqIjEn+ZXIIfgP2bA="

VERIFY = r"""
$ErrorActionPreference = 'Stop'
$key = [Security.Cryptography.RSACryptoServiceProvider]::new([Security.Cryptography.CspParameters]::new(24))
$key.PersistKeyInCsp = $false
$key.ImportCspBlob([Convert]::FromBase64String($env:RUBINHO_KEY))
$payload = [Text.Encoding]::ASCII.GetBytes($env:RUBINHO_RELEASE)
$sig = [Convert]::FromBase64String($env:RUBINHO_SIGNATURE)
if (!$key.VerifyData($payload, 'SHA256', $sig)) { exit 1 }
[Console]::WriteLine('verified')
"""

# Wait for the PyInstaller parent to release the image. Never kill a running copy.
APPLY = r"""
$ErrorActionPreference = 'Stop'
$source = $env:RUBINHO_STAGE
$target = $env:RUBINHO_TARGET
$backup = $target + '.previous'
$failure = $target + '.update-failed'
try {
    for ($i = 0; $i -lt 120; $i++) {
        Start-Sleep -Milliseconds 500
        if (!(Test-Path -LiteralPath $target -PathType Leaf)) { exit 1 }
        try {
            $stream = [IO.File]::Open($target, 'Open', 'ReadWrite', 'None')
            $stream.Dispose()
        } catch [IO.IOException] { continue }
        if ((Get-FileHash -LiteralPath $target -Algorithm SHA256).Hash -ne $env:RUBINHO_OLD) { exit 1 }
        if ((Get-FileHash -LiteralPath $source -Algorithm SHA256).Hash -ne $env:RUBINHO_HASH) { throw 'Invalid download' }
        [IO.File]::Replace($source, $target, $backup)
        exit 0
    }
    throw 'Recorder still running'
} catch {
    [IO.File]::WriteAllText($failure, 'Update failed')
    exit 1
}
"""


def powershell(script, **values):
    binary = Path(os.environ["SystemRoot"]) / "System32/WindowsPowerShell/v1.0/powershell.exe"
    return dict(args=[str(binary), "-NoProfile", "-NonInteractive", "-Command", script],
                env={**os.environ, **{"RUBINHO_" + k: v for k, v in values.items()}},
                creationflags=subprocess.CREATE_NO_WINDOW, stdin=subprocess.DEVNULL,
                stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)


def version(value):
    if not isinstance(value, str) or not re.fullmatch(r"(?:0|[1-9][0-9]{0,4})(?:\.(?:0|[1-9][0-9]{0,4})){2}", value):
        raise ValueError("Invalid version")
    return tuple(map(int, value.split(".")))


def authenticate(release):
    name, size, digest = release["version"], release["size"], release["sha256"]
    version(name)
    if type(size) is not int or not 0 < size <= LIMIT or not re.fullmatch("[0-9a-f]{64}", digest):
        raise ValueError("Invalid release metadata")
    signature = release["signature"]
    if not isinstance(signature, str) or not re.fullmatch("[A-Za-z0-9+/=]{512}", signature):
        raise ValueError("Invalid release signature")
    payload = f"rubinho/windows-x64/{name}/{size}/{digest}"
    command = powershell(VERIFY, KEY=PUBLIC_KEY, RELEASE=payload, SIGNATURE=signature)
    command["stdout"] = subprocess.PIPE
    result = subprocess.run(**command, timeout=TIMEOUT)
    if result.returncode or result.stdout.strip() != b"verified":
        raise ValueError("Untrusted release")


def latest(current=VERSION):
    with open_verified(urlopen, BASE + "latest.json", TIMEOUT, 4096) as response:
        release = json.loads(response.read(4096))
    authenticate(release)
    return release if version(release["version"]) > version(current) else None


def download(release, folder):
    digest = release["sha256"]
    target = folder / ("Rubinho-" + digest + ".pending")
    size = release["size"]
    if target.is_file() and target.stat().st_size == size and checksum(target) == digest:
        return target
    with tempfile.NamedTemporaryFile(dir=folder, prefix="Rubinho-", suffix=".part", delete=False) as out:
        temp = Path(out.name)
    try:
        url = BASE + "Rubinho-Recorder.exe"
        with open_verified(urlopen, url, TIMEOUT, size) as response, temp.open("wb") as out:
            while chunk := response.read(256 * 1024):
                if out.tell() + len(chunk) > size:
                    raise ValueError("Oversized download")
                out.write(chunk)
        if temp.stat().st_size != size or checksum(temp) != digest:
            raise ValueError("Invalid download")
        temp.replace(target)
        return target
    finally:
        temp.unlink(missing_ok=True)


def checksum(path):
    with path.open("rb") as stream:
        return hashlib.file_digest(stream, "sha256").hexdigest()


def apply_on_exit(stage, release):
    target = Path(sys.executable)
    if (not getattr(sys, "frozen", False) or target.name != APP or stage.parent != target.parent
            or version(release["version"]) <= version(VERSION)):
        raise ValueError("Invalid update target")
    # The release was authenticated before download. Pin both files across the handoff.
    return subprocess.Popen(**powershell(APPLY, STAGE=str(stage), TARGET=str(target),
                                        HASH=release["sha256"], OLD=checksum(target)))
