"""Format registry: which formats exist, which categories they belong to and which conversions are allowed."""

from __future__ import annotations

from .errors import ERR_UNSUPPORTED, ConversionError

CATEGORY_FORMATS: dict[str, list[str]] = {
    "image": ["jpg", "jpeg", "png", "webp", "svg", "ico", "gif", "heic", "avif"],
    "document": ["pdf", "docx", "xlsx"],
    "audio": ["mp3", "wav", "ogg", "m4a", "opus", "aac"],
    "data": ["json", "bson", "csv", "xml"],
}

# Extension (lowercase, without dot) -> format name.
EXTENSION_TO_FORMAT: dict[str, str] = {
    "jpg": "jpg", "jpeg": "jpeg", "png": "png", "webp": "webp", "svg": "svg",
    "ico": "ico", "gif": "gif", "heic": "heic", "heif": "heic", "avif": "avif",
    "pdf": "pdf", "docx": "docx", "xlsx": "xlsx",
    "mp3": "mp3", "wav": "wav", "ogg": "ogg", "oga": "ogg", "m4a": "m4a",
    "opus": "opus", "aac": "aac",
    "json": "json", "bson": "bson", "csv": "csv", "xml": "xml",
}

# Formats that are the same thing under two names; converting between them is a no-op, so it is rejected.
_CANONICAL = {"jpeg": "jpg", "heif": "heic"}

MIME_TYPES: dict[str, str] = {
    "jpg": "image/jpeg", "jpeg": "image/jpeg", "png": "image/png", "webp": "image/webp",
    "svg": "image/svg+xml", "ico": "image/vnd.microsoft.icon", "gif": "image/gif",
    "heic": "image/heic", "avif": "image/avif",
    "pdf": "application/pdf",
    "docx": "application/vnd.openxmlformats-officedocument.wordprocessingml.document",
    "xlsx": "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
    "mp3": "audio/mpeg", "wav": "audio/wav", "ogg": "audio/ogg", "m4a": "audio/mp4",
    "opus": "audio/ogg", "aac": "audio/aac",
    "json": "application/json", "bson": "application/bson", "csv": "text/csv", "xml": "application/xml",
}


def canonical(fmt: str) -> str:
    name = fmt.strip().lower().lstrip(".")
    return _CANONICAL.get(name, name)


def format_for_extension(filename: str) -> str | None:
    if "." not in filename:
        return None
    return EXTENSION_TO_FORMAT.get(filename.rsplit(".", 1)[1].lower())


def category_of(fmt: str) -> str | None:
    canon = canonical(fmt)
    for category, formats in CATEGORY_FORMATS.items():
        if canon in {canonical(f) for f in formats}:
            return category
    return None


def validate_conversion(src_fmt: str, dst_fmt: str) -> str:
    """Return the category of a valid conversion, or raise ConversionError."""
    src_cat, dst_cat = category_of(src_fmt), category_of(dst_fmt)
    if src_cat is None or dst_cat is None:
        raise ConversionError(ERR_UNSUPPORTED, f"Unknown format: {src_fmt!r} -> {dst_fmt!r}.")
    if src_cat != dst_cat:
        raise ConversionError(
            ERR_UNSUPPORTED,
            f"Cannot convert {src_fmt.upper()} to {dst_fmt.upper()}: formats must belong to the same category.",
        )
    if canonical(src_fmt) == canonical(dst_fmt):
        raise ConversionError(ERR_UNSUPPORTED, f"Source and target are both {src_fmt.upper()}; nothing to convert.")
    return src_cat


def targets_for(src_fmt: str) -> list[str]:
    category = category_of(src_fmt)
    if category is None:
        return []
    canon = canonical(src_fmt)
    return [f for f in CATEGORY_FORMATS[category] if canonical(f) != canon]


def describe_formats() -> list[dict]:
    result = []
    for category, formats in CATEGORY_FORMATS.items():
        for fmt in formats:
            result.append(
                {
                    "format": fmt,
                    "category": category,
                    "targets": targets_for(fmt),
                    "mime_type": MIME_TYPES[fmt],
                }
            )
    return result
