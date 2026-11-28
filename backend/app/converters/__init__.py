"""Dispatch a single file conversion to the converter for its category."""

from __future__ import annotations

from pathlib import Path

from ..formats import canonical, validate_conversion
from .audio import convert_audio
from .data import convert_data
from .document import convert_document
from .image import convert_image


def convert_file(src: Path, src_fmt: str, dst: Path, dst_fmt: str) -> None:
    category = validate_conversion(src_fmt, dst_fmt)
    src_c, dst_c = canonical(src_fmt), canonical(dst_fmt)
    if category == "image":
        convert_image(src, src_c, dst, dst_c)
    elif category == "document":
        convert_document(src, src_c, dst, dst_c)
    elif category == "audio":
        convert_audio(src, src_c, dst, dst_c)
    else:
        convert_data(src, src_c, dst, dst_c)
