"""Audio conversions through FFmpeg (streamed by ffmpeg itself, so memory stays flat for large files)."""

from __future__ import annotations

import os
from pathlib import Path

from ..errors import ERR_UNSUPPORTED, ConversionError
from .common import ffmpeg_binary, run_process

# Encoder and container settings per target format.
TARGETS: dict[str, list[str]] = {
    "mp3": ["-c:a", "libmp3lame", "-b:a", "192k", "-f", "mp3"],
    "wav": ["-c:a", "pcm_s16le", "-f", "wav"],
    "ogg": ["-c:a", "libvorbis", "-q:a", "5", "-f", "ogg"],
    "m4a": ["-c:a", "aac", "-b:a", "192k", "-f", "ipod"],
    "opus": ["-c:a", "libopus", "-b:a", "128k", "-f", "ogg"],
    "aac": ["-c:a", "aac", "-b:a", "192k", "-f", "adts"],
}

# Per-file ffmpeg timeout (seconds); a 2 GB file is typically well under this.
TIMEOUT_SECONDS = 3600


def convert_audio(src: Path, src_fmt: str, dst: Path, dst_fmt: str) -> None:
    if dst_fmt not in TARGETS:
        raise ConversionError(ERR_UNSUPPORTED, f"{dst_fmt.upper()} is not a supported audio output.")
    cmd = [
        ffmpeg_binary(),
        "-hide_banner",
        "-nostdin",
        "-loglevel",
        "error",
        "-y",
        "-i",
        str(src),
        "-map",
        "0:a:0",  # first audio stream only; cover art and video streams are dropped
        "-map_metadata",
        "0",
        "-threads",
        str(max(1, (os.cpu_count() or 2) // 2)),
        *TARGETS[dst_fmt],
        str(dst),
    ]
    run_process(cmd, TIMEOUT_SECONDS, "Audio conversion")
