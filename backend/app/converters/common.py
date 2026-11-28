"""Helpers shared by the converter modules: external process execution and error mapping."""

from __future__ import annotations

import os
import shutil
import subprocess
from pathlib import Path

from ..errors import ERR_CONVERSION_FAILED, ERR_DEPENDENCY_MISSING, ConversionError

FFMPEG_BIN = os.environ.get("FFMPEG_BIN", "ffmpeg")
SOFFICE_BIN = os.environ.get("SOFFICE_BIN", "soffice")

_SOFFICE_FALLBACKS = [
    r"C:\Program Files\LibreOffice\program\soffice.exe",
    r"C:\Program Files (x86)\LibreOffice\program\soffice.exe",
    "/usr/bin/soffice",
    "/usr/lib/libreoffice/program/soffice",
]


def find_binary(name: str, fallbacks: list[str] | None = None) -> str:
    found = shutil.which(name)
    if found:
        return found
    for candidate in fallbacks or []:
        if Path(candidate).is_file():
            return candidate
    raise ConversionError(
        ERR_DEPENDENCY_MISSING,
        f"Required tool '{name}' is not installed on the server.",
        status=500,
    )


def run_process(cmd: list[str], timeout: int, label: str) -> subprocess.CompletedProcess:
    try:
        result = subprocess.run(
            cmd,
            capture_output=True,
            timeout=timeout,
            check=False,
        )
    except subprocess.TimeoutExpired as exc:
        raise ConversionError(
            "TIMEOUT", f"{label} did not finish within {timeout} seconds.", status=504
        ) from exc
    if result.returncode != 0:
        stderr = result.stderr.decode("utf-8", "replace").strip()
        tail = "\n".join(stderr.splitlines()[-5:]) or f"exit code {result.returncode}"
        raise ConversionError(ERR_CONVERSION_FAILED, f"{label} failed: {tail}")
    return result


def ffmpeg_binary() -> str:
    return find_binary(FFMPEG_BIN, [r"C:\ffmpeg\bin\ffmpeg.exe"])


def soffice_binary() -> str:
    return find_binary(SOFFICE_BIN, _SOFFICE_FALLBACKS)
