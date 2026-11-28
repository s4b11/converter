"""Image conversions (Pillow, pillow-heif, cairosvg)."""

from __future__ import annotations

import base64
import io
from pathlib import Path

from PIL import Image, ImageOps, UnidentifiedImageError

from ..errors import ERR_INVALID_INPUT, ConversionError

from pillow_heif import register_heif_opener

register_heif_opener()  # HEIC/HEIF read and write; AVIF uses Pillow's built-in plugin

# Refuse decoding anything larger than this, to keep worker memory bounded (~120 MP ≈ 480 MB RGBA).
MAX_PIXELS = 120_000_000

PIL_FORMATS = {
    "jpg": "JPEG",
    "png": "PNG",
    "webp": "WEBP",
    "ico": "ICO",
    "gif": "GIF",
    "heic": "HEIF",
    "avif": "AVIF",
}

ICO_SIZES = [(16, 16), (32, 32), (48, 48), (64, 64), (128, 128), (256, 256)]


def _render_svg(src: Path) -> bytes:
    """Render SVG to PNG bytes: CairoSVG when libcairo is present, otherwise PyMuPDF."""
    try:
        import cairosvg

        return cairosvg.svg2png(url=str(src))
    except OSError:
        pass  # libcairo is not installed on this machine; fall back below
    except Exception as exc:
        raise ConversionError(ERR_INVALID_INPUT, f"The SVG could not be rendered: {exc}") from exc
    try:
        import pymupdf

        with pymupdf.open(str(src)) as doc:
            # 72 dpi maps one SVG unit to one pixel.
            return doc[0].get_pixmap(dpi=72, alpha=True).tobytes("png")
    except Exception as exc:
        raise ConversionError(ERR_INVALID_INPUT, f"The SVG could not be rendered: {exc}") from exc


def _open(src: Path, src_fmt: str) -> Image.Image:
    if src_fmt == "svg":
        img = Image.open(io.BytesIO(_render_svg(src)))
    else:
        try:
            img = Image.open(src)
        except (UnidentifiedImageError, OSError) as exc:
            raise ConversionError(
                ERR_INVALID_INPUT, "The file is not a readable image (it may be corrupt)."
            ) from exc

    width, height = img.size
    if width * height > MAX_PIXELS:
        raise ConversionError(
            ERR_INVALID_INPUT,
            f"Image is {width}x{height}px; the limit is {MAX_PIXELS:,} pixels.",
        )
    try:
        # Returns a fully loaded copy with EXIF orientation applied.
        return ImageOps.exif_transpose(img)
    finally:
        img.close()


def _has_alpha(img: Image.Image) -> bool:
    return img.mode in ("RGBA", "LA", "PA") or (img.mode == "P" and "transparency" in img.info)


def _flatten_on_white(img: Image.Image) -> Image.Image:
    if not _has_alpha(img):
        return img.convert("RGB")
    rgba = img.convert("RGBA")
    background = Image.new("RGBA", rgba.size, (255, 255, 255, 255))
    return Image.alpha_composite(background, rgba).convert("RGB")


def _normalize_mode(img: Image.Image) -> Image.Image:
    if img.mode in ("RGB", "RGBA"):
        return img
    return img.convert("RGBA" if _has_alpha(img) else "RGB")


def _pad_to_square(img: Image.Image) -> Image.Image:
    """Icons are square: centre the image on a transparent square canvas instead of distorting it."""
    width, height = img.size
    if width == height:
        return img
    side = max(width, height)
    canvas = Image.new("RGBA", (side, side), (0, 0, 0, 0))
    canvas.paste(img.convert("RGBA"), ((side - width) // 2, (side - height) // 2))
    return canvas


def _to_gif(img: Image.Image) -> Image.Image:
    """Quantize to 255 colours and keep transparency using palette index 255."""
    if not _has_alpha(img):
        return img.convert("RGB").quantize(colors=256, method=Image.Quantize.MEDIANCUT)
    alpha = img.convert("RGBA").getchannel("A")
    palette_img = img.convert("RGB").quantize(colors=255, method=Image.Quantize.MEDIANCUT)
    mask = alpha.point(lambda a: 255 if a < 128 else 0)
    palette_img.paste(255, mask=mask)
    palette_img.info["transparency"] = 255
    return palette_img


def _write_svg(img: Image.Image, dst: Path) -> None:
    """Wrap the raster image in an SVG container (a bitmap embedded in SVG, not a vector trace)."""
    buffer = io.BytesIO()
    img.convert("RGBA").save(buffer, format="PNG")
    encoded = base64.b64encode(buffer.getvalue()).decode("ascii")
    w, h = img.size
    svg = (
        '<?xml version="1.0" encoding="UTF-8"?>\n'
        f'<svg xmlns="http://www.w3.org/2000/svg" xmlns:xlink="http://www.w3.org/1999/xlink" '
        f'width="{w}" height="{h}" viewBox="0 0 {w} {h}">\n'
        f'  <image width="{w}" height="{h}" preserveAspectRatio="none" '
        f'xlink:href="data:image/png;base64,{encoded}" />\n'
        "</svg>\n"
    )
    dst.write_text(svg, encoding="utf-8")


def convert_image(src: Path, src_fmt: str, dst: Path, dst_fmt: str) -> None:
    img = _open(src, src_fmt)
    try:
        if dst_fmt == "svg":
            _write_svg(img, dst)
            return

        save_kwargs: dict = {}
        if dst_fmt == "jpg":
            img = _flatten_on_white(img)
            save_kwargs = {"quality": 92, "optimize": True}
        elif dst_fmt == "gif":
            img = _to_gif(img)
            save_kwargs = {"optimize": True}
        elif dst_fmt == "ico":
            img = _pad_to_square(_normalize_mode(img))
            fitting = [s for s in ICO_SIZES if s[0] <= max(img.size)]
            save_kwargs = {"sizes": fitting or [(16, 16)]}
        elif dst_fmt == "webp":
            img = _normalize_mode(img)
            save_kwargs = {"quality": 90, "method": 4}
        elif dst_fmt == "heic":
            img = _normalize_mode(img)
            save_kwargs = {"quality": 90}
        elif dst_fmt == "avif":
            img = _normalize_mode(img)
            save_kwargs = {"quality": 70}
        elif dst_fmt == "png":
            img = _normalize_mode(img)
            save_kwargs = {"optimize": True}

        img.save(dst, format=PIL_FORMATS[dst_fmt], **save_kwargs)
    finally:
        img.close()
