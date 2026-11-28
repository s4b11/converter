"""Document conversions: PDF / DOCX / XLSX.

- PDF -> DOCX : pdf2docx (layout-preserving, pure Python)
- PDF -> XLSX : pdfplumber (tables first, text lines as fallback), written with openpyxl's streaming writer
- DOCX -> XLSX, XLSX -> DOCX : python-docx / openpyxl
- DOCX/XLSX -> PDF : LibreOffice headless (required for high-fidelity Office rendering)
"""

from __future__ import annotations

import re
import shutil
import tempfile
from datetime import date, datetime
from pathlib import Path
from typing import Any

from ..errors import ERR_CONVERSION_FAILED, ERR_INVALID_INPUT, ERR_UNSUPPORTED, ConversionError
from .common import run_process, soffice_binary

SOFFICE_TIMEOUT_SECONDS = 900
MAX_DOCX_ROWS_PER_SHEET = 20_000  # Word tables become unusable beyond this and python-docx holds them in memory

_ILLEGAL_XML_CHARS = re.compile(r"[\x00-\x08\x0b\x0c\x0e-\x1f]")


def _clean(value: Any) -> Any:
    """Make a value safe for openpyxl (no control characters, no unsupported types)."""
    if value is None:
        return None
    if isinstance(value, (int, float, bool, datetime, date)):
        return value
    text = _ILLEGAL_XML_CHARS.sub("", str(value))
    return text[:32767]


def _as_text(value: Any) -> str:
    if value is None:
        return ""
    if isinstance(value, (datetime, date)):
        return value.isoformat()
    return _ILLEGAL_XML_CHARS.sub("", str(value))


def convert_document(src: Path, src_fmt: str, dst: Path, dst_fmt: str) -> None:
    pair = (src_fmt, dst_fmt)
    if pair == ("pdf", "docx"):
        return _pdf_to_docx(src, dst)
    if pair == ("pdf", "xlsx"):
        return _pdf_to_xlsx(src, dst)
    if pair == ("docx", "xlsx"):
        return _docx_to_xlsx(src, dst)
    if pair == ("xlsx", "docx"):
        return _xlsx_to_docx(src, dst)
    if dst_fmt == "pdf" and src_fmt in ("docx", "xlsx"):
        return _soffice_convert(src, dst, "pdf")
    raise ConversionError(ERR_UNSUPPORTED, f"{src_fmt.upper()} to {dst_fmt.upper()} is not supported.")


def _pdf_to_docx(src: Path, dst: Path) -> None:
    from pdf2docx import Converter

    converter = Converter(str(src))
    try:
        converter.convert(str(dst))
    finally:
        converter.close()


def _pdf_to_xlsx(src: Path, dst: Path) -> None:
    import pdfplumber
    from openpyxl import Workbook

    workbook = Workbook(write_only=True)
    sheet = workbook.create_sheet("Extracted")
    with pdfplumber.open(src) as pdf:
        for page_no, page in enumerate(pdf.pages, start=1):
            sheet.append([f"Page {page_no}"])
            tables = page.extract_tables()
            if tables:
                for table in tables:
                    for row in table:
                        sheet.append([_clean(cell) for cell in row])
                    sheet.append([])
            else:
                for line in (page.extract_text() or "").splitlines():
                    sheet.append([_clean(line)])
            sheet.append([])
            page.flush_cache()  # release pdfplumber's per-page cache so memory stays flat
    workbook.save(dst)


def _docx_to_xlsx(src: Path, dst: Path) -> None:
    from docx import Document
    from openpyxl import Workbook

    document = Document(str(src))
    workbook = Workbook(write_only=True)
    text_sheet = workbook.create_sheet("Text")
    for paragraph in document.paragraphs:
        text_sheet.append([_clean(paragraph.text)])
    for index, table in enumerate(document.tables, start=1):
        sheet = workbook.create_sheet(f"Table {index}")
        for row in table.rows:
            sheet.append([_clean(cell.text) for cell in row.cells])
    workbook.save(dst)


def _xlsx_to_docx(src: Path, dst: Path) -> None:
    from docx import Document
    from openpyxl import load_workbook

    workbook = load_workbook(src, read_only=True, data_only=True)
    try:
        document = Document()
        for index, sheet in enumerate(workbook.worksheets):
            if index:
                document.add_page_break()
            document.add_heading(sheet.title, level=1)
            rows = []
            for row in sheet.iter_rows(values_only=True):
                rows.append(row)
                if len(rows) > MAX_DOCX_ROWS_PER_SHEET:
                    raise ConversionError(
                        ERR_INVALID_INPUT,
                        f"Sheet '{sheet.title}' has more than {MAX_DOCX_ROWS_PER_SHEET:,} rows, "
                        "which is too many for a Word table.",
                    )
            if not rows:
                document.add_paragraph("(empty sheet)")
                continue
            columns = max(len(row) for row in rows)
            table = document.add_table(rows=0, cols=columns)
            table.style = document.styles["Table Grid"]
            for row in rows:
                cells = table.add_row().cells
                for i, value in enumerate(row):
                    cells[i].text = _as_text(value)
        document.save(dst)
    finally:
        workbook.close()


def _soffice_convert(src: Path, dst: Path, target_ext: str) -> None:
    soffice = soffice_binary()
    out_dir = Path(tempfile.mkdtemp(prefix="lo-out-"))
    # A private profile per run lets several LibreOffice conversions run concurrently.
    profile_dir = Path(tempfile.mkdtemp(prefix="lo-profile-"))
    try:
        cmd = [
            soffice,
            f"-env:UserInstallation={profile_dir.as_uri()}",
            "--headless",
            "--norestore",
            "--nolockcheck",
            "--convert-to",
            target_ext,
            "--outdir",
            str(out_dir),
            str(src),
        ]
        run_process(cmd, SOFFICE_TIMEOUT_SECONDS, "Office rendering")
        produced = out_dir / f"{src.stem}.{target_ext}"
        if not produced.is_file():
            raise ConversionError(ERR_CONVERSION_FAILED, "LibreOffice did not produce an output file.")
        shutil.move(str(produced), dst)
    finally:
        shutil.rmtree(out_dir, ignore_errors=True)
        shutil.rmtree(profile_dir, ignore_errors=True)
