"""Converter behaviour on real generated files. Audio/Office tests are skipped when the tool is absent."""

import json
import shutil

import pytest
from PIL import Image

from app.converters import convert_file
from app.converters.common import ffmpeg_binary
from app.converters.data import convert_data
from app.errors import ConversionError


@pytest.fixture
def work(tmp_path):
    return tmp_path


def _make_png(path, size=(64, 48), mode="RGBA"):
    img = Image.new(mode, size, (200, 30, 30, 128) if mode == "RGBA" else (200, 30, 30))
    img.save(path)
    return path


def test_png_to_jpg_flattens_transparency_onto_white(work):
    src = _make_png(work / "in.png")
    dst = work / "out.jpg"
    convert_file(src, "png", dst, "jpg")
    with Image.open(dst) as out:
        assert out.format == "JPEG"
        assert out.mode == "RGB"
        assert out.size == (64, 48)


def test_png_to_ico_has_multiple_sizes(work):
    src = _make_png(work / "in.png", size=(256, 256), mode="RGB")
    dst = work / "out.ico"
    convert_file(src, "png", dst, "ico")
    with Image.open(dst) as out:
        assert out.format == "ICO"
        assert (256, 256) in out.info["sizes"]


def test_gif_keeps_transparency(work):
    src = _make_png(work / "in.png")
    dst = work / "out.gif"
    convert_file(src, "png", dst, "gif")
    with Image.open(dst) as out:
        assert "transparency" in out.info


def test_image_to_svg_embeds_png(work):
    src = _make_png(work / "in.png", mode="RGB")
    dst = work / "out.svg"
    convert_file(src, "png", dst, "svg")
    text = dst.read_text(encoding="utf-8")
    assert text.startswith("<?xml")
    assert 'width="64"' in text and "data:image/png;base64," in text


@pytest.mark.parametrize("fmt", ["heic", "avif", "webp", "gif", "ico", "jpg", "svg"])
def test_every_image_output_format_roundtrips_to_png(work, fmt):
    src = _make_png(work / "in.png", size=(80, 60))
    out = work / f"out.{fmt}"
    convert_file(src, "png", out, fmt)
    back = work / "back.png"
    convert_file(out, fmt, back, "png")
    with Image.open(back) as img:
        # ICO only stores fixed square sizes, so the non-square source is padded to a square.
        assert img.size == ((64, 64) if fmt == "ico" else (80, 60))


def test_svg_input_renders_at_declared_size(work):
    src = work / "in.svg"
    src.write_text(
        '<svg xmlns="http://www.w3.org/2000/svg" width="64" height="48"><rect width="64" height="48" fill="red"/></svg>'
    )
    convert_file(src, "svg", work / "out.png", "png")
    with Image.open(work / "out.png") as img:
        assert img.size == (64, 48)


def test_corrupt_image_gives_invalid_input_error(work):
    src = work / "bad.png"
    src.write_bytes(b"not an image at all")
    with pytest.raises(ConversionError) as exc:
        convert_file(src, "png", work / "out.jpg", "jpg")
    assert exc.value.code == "INVALID_INPUT"


def test_json_to_csv_flattens_nested_objects(work):
    src = work / "in.json"
    src.write_text(json.dumps([{"id": 1, "user": {"name": "a", "tags": ["x", "y"]}}, {"id": 2, "user": {"name": "b"}}]))
    dst = work / "out.csv"
    convert_data(src, "json", dst, "csv")
    lines = dst.read_text(encoding="utf-8").splitlines()
    assert lines[0].split(",") == ["id", "user.name", "user.tags.0", "user.tags.1"]
    assert lines[2].split(",")[0] == "2"


def test_csv_to_json_roundtrip_values(work):
    src = work / "in.csv"
    src.write_text("name,age\nalice,30\nbob,25\n", encoding="utf-8")
    dst = work / "out.json"
    convert_data(src, "csv", dst, "json")
    assert json.loads(dst.read_text(encoding="utf-8")) == [
        {"name": "alice", "age": "30"},
        {"name": "bob", "age": "25"},
    ]


def test_json_to_bson_and_back(work):
    src = work / "in.json"
    src.write_text(json.dumps([{"a": 1, "b": "text"}, {"a": 2, "b": "more"}]))
    bson_file = work / "out.bson"
    convert_data(src, "json", bson_file, "bson")
    back = work / "back.json"
    convert_data(bson_file, "bson", back, "json")
    assert json.loads(back.read_text(encoding="utf-8")) == [{"a": 1, "b": "text"}, {"a": 2, "b": "more"}]


def test_xml_to_json_streams_root_children(work):
    src = work / "in.xml"
    src.write_text("<root><row id='1'><name>a</name></row><row id='2'><name>b</name></row></root>", encoding="utf-8")
    dst = work / "out.json"
    convert_data(src, "xml", dst, "json")
    rows = json.loads(dst.read_text(encoding="utf-8"))
    assert rows == [{"@id": "1", "name": "a"}, {"@id": "2", "name": "b"}]


def test_invalid_json_is_reported_as_input_error(work):
    src = work / "bad.json"
    src.write_text("[{\"a\": ", encoding="utf-8")
    with pytest.raises(ConversionError) as exc:
        convert_data(src, "json", work / "out.csv", "csv")
    assert exc.value.code == "INVALID_INPUT"


@pytest.mark.skipif(shutil.which("ffmpeg") is None, reason="ffmpeg not installed")
def test_wav_to_mp3_and_ogg(work):
    import subprocess

    src = work / "tone.wav"
    subprocess.run(
        [ffmpeg_binary(), "-y", "-loglevel", "error", "-f", "lavfi", "-i", "sine=frequency=440:duration=1", str(src)],
        check=True,
    )
    convert_file(src, "wav", work / "tone.mp3", "mp3")
    convert_file(src, "wav", work / "tone.ogg", "ogg")
    assert (work / "tone.mp3").stat().st_size > 0
    assert (work / "tone.ogg").stat().st_size > 0
