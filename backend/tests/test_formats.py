import pytest

from app.errors import ConversionError
from app.formats import format_for_extension, targets_for, validate_conversion


@pytest.mark.parametrize(
    ("src", "dst", "category"),
    [
        ("png", "webp", "image"),
        ("heic", "avif", "image"),
        ("svg", "ico", "image"),
        ("docx", "pdf", "document"),
        ("pdf", "xlsx", "document"),
        ("mp3", "opus", "audio"),
        ("m4a", "aac", "audio"),
        ("json", "csv", "data"),
        ("xml", "bson", "data"),
    ],
)
def test_valid_conversions_return_category(src, dst, category):
    assert validate_conversion(src, dst) == category


@pytest.mark.parametrize(("src", "dst"), [("png", "mp3"), ("pdf", "png"), ("csv", "pdf")])
def test_cross_category_conversions_are_rejected(src, dst):
    with pytest.raises(ConversionError) as exc:
        validate_conversion(src, dst)
    assert exc.value.code == "UNSUPPORTED_CONVERSION"


def test_same_format_is_rejected_including_jpeg_alias():
    with pytest.raises(ConversionError):
        validate_conversion("jpg", "jpeg")


def test_extension_lookup_is_case_insensitive_and_handles_aliases():
    assert format_for_extension("PHOTO.JPEG") == "jpeg"
    assert format_for_extension("scan.HEIF") == "heic"
    assert format_for_extension("noextension") is None


def test_targets_exclude_source_format():
    assert "png" not in targets_for("png")
    assert "jpeg" not in targets_for("jpg")
    assert targets_for("pdf") == ["docx", "xlsx"]
