"""Structured data conversions: JSON, BSON, CSV, XML.

Records are streamed one at a time (ijson / csv / xmltodict callbacks / bson.decode_file_iter), so
memory use is bounded by the size of a single record rather than the whole file. The output is
written incrementally as well.

Tabular formats (CSV) are the flat view of a record list. Converting nested JSON/XML to CSV
flattens nested keys with a dot separator; converting CSV to JSON/XML yields one object per row.
"""

from __future__ import annotations

import csv
import json
from collections.abc import Callable, Iterator
from decimal import Decimal
from pathlib import Path
from typing import Any

import xml.etree.ElementTree as ET

import bson
import ijson
import xmltodict
from bson import json_util

from ..errors import ERR_INVALID_INPUT, ERR_UNSUPPORTED, ConversionError

ROOT_TAG = "root"
ITEM_TAG = "item"
MAX_CSV_FIELD_SIZE = 10 * 1024 * 1024
csv.field_size_limit(MAX_CSV_FIELD_SIZE)


def convert_data(src: Path, src_fmt: str, dst: Path, dst_fmt: str) -> None:
    if dst_fmt == "csv":
        return _write_csv(src, src_fmt, dst)
    if dst_fmt == "json":
        writer = _write_json
    elif dst_fmt == "bson":
        writer = _write_bson
    elif dst_fmt == "xml":
        writer = _write_xml
    else:
        raise ConversionError(ERR_UNSUPPORTED, f"{dst_fmt.upper()} is not a supported data output.")
    writer(_read_records(src, src_fmt), dst)


def _read_records(src: Path, src_fmt: str) -> Iterator[Any]:
    readers: dict[str, Callable[[Path], Iterator[Any]]] = {
        "json": _read_json,
        "bson": _read_bson,
        "csv": _read_csv,
        "xml": _read_xml,
    }
    if src_fmt not in readers:
        raise ConversionError(ERR_UNSUPPORTED, f"{src_fmt.upper()} is not a supported data input.")
    return readers[src_fmt](src)


def _read_json(src: Path) -> Iterator[Any]:
    """Yield the items of a top-level JSON array, or the single top-level object/value."""
    try:
        with src.open("rb") as fh:
            first = _peek_non_space(fh)
            fh.seek(0)
            if first == b"[":
                yield from ijson.items(fh, "item", use_float=True)
            else:
                yield from ijson.items(fh, "", use_float=True)
    except ijson.JSONError as exc:
        raise ConversionError(ERR_INVALID_INPUT, f"Invalid JSON: {exc}") from exc


def _peek_non_space(fh) -> bytes:
    while True:
        ch = fh.read(1)
        if not ch:
            return b""
        if not ch.isspace():
            return ch


def _read_bson(src: Path) -> Iterator[Any]:
    try:
        with src.open("rb") as fh:
            yield from bson.decode_file_iter(fh)
    except bson.errors.InvalidBSON as exc:
        raise ConversionError(ERR_INVALID_INPUT, f"Invalid BSON: {exc}") from exc


def _read_csv(src: Path) -> Iterator[dict[str, str]]:
    try:
        with src.open("r", encoding="utf-8-sig", newline="") as fh:
            yield from csv.DictReader(fh)
    except UnicodeDecodeError as exc:
        raise ConversionError(ERR_INVALID_INPUT, "CSV must be UTF-8 encoded.") from exc
    except csv.Error as exc:
        raise ConversionError(ERR_INVALID_INPUT, f"Invalid CSV: {exc}") from exc


def _read_xml(src: Path) -> Iterator[Any]:
    """Stream the children of the document root. Each child element becomes one record.

    iterparse emits events as the file is read; a child element is converted and removed from the
    tree as soon as it closes, so only one record is held in memory at a time.
    """
    depth = 0
    root: ET.Element | None = None
    try:
        with src.open("rb") as fh:
            for event, elem in ET.iterparse(fh, events=("start", "end")):
                if event == "start":
                    depth += 1
                    if depth == 1:
                        root = elem
                    continue
                if depth == 2 and root is not None:
                    parsed = xmltodict.parse(ET.tostring(elem, encoding="unicode"))
                    yield next(iter(parsed.values()), None)
                    root.remove(elem)
                depth -= 1
    except ConversionError:
        raise
    except ET.ParseError as exc:
        raise ConversionError(ERR_INVALID_INPUT, f"Invalid XML: {exc}") from exc


def _json_default(value: Any) -> Any:
    if isinstance(value, Decimal):
        return float(value)
    if isinstance(value, bytes):
        return value.decode("utf-8", "replace")
    return json_util.default(value)


def _write_json(records: Iterator[Any], dst: Path) -> None:
    with dst.open("w", encoding="utf-8") as fh:
        fh.write("[")
        first = True
        for record in records:
            if not first:
                fh.write(",\n")
            fh.write(json.dumps(record, default=_json_default, ensure_ascii=False))
            first = False
        fh.write("]\n")


def _write_bson(records: Iterator[Any], dst: Path) -> None:
    with dst.open("wb") as fh:
        for record in records:
            if not isinstance(record, dict):
                # BSON documents must be objects; wrap scalars the same way MongoDB exports do.
                record = {"value": record}
            fh.write(bson.encode(record))


def _flatten(record: Any, prefix: str = "", out: dict[str, Any] | None = None) -> dict[str, Any]:
    out = {} if out is None else out
    if isinstance(record, dict):
        if not record and prefix:
            out[prefix] = "{}"
        for key, value in record.items():
            _flatten(value, f"{prefix}.{key}" if prefix else str(key), out)
    elif isinstance(record, list):
        if not record and prefix:
            out[prefix] = "[]"
        for index, value in enumerate(record):
            _flatten(value, f"{prefix}.{index}" if prefix else str(index), out)
    else:
        out[prefix or "value"] = _cell(record)
    return out


def _cell(value: Any) -> Any:
    if value is None:
        return ""
    if isinstance(value, bool):
        return "true" if value else "false"
    if isinstance(value, (dict, list)):
        return json.dumps(value, default=_json_default, ensure_ascii=False)
    if isinstance(value, bytes):
        return value.decode("utf-8", "replace")
    if isinstance(value, Decimal):
        return str(value)
    return value


def _write_csv(src: Path, src_fmt: str, dst: Path) -> None:
    """Two streaming passes: the first collects the union of flattened column names, the second writes rows.

    Reading the source twice keeps memory flat; the alternative would be buffering every row.
    """
    columns: dict[str, None] = {}
    for record in _read_records(src, src_fmt):
        for key in _flatten(record):
            columns.setdefault(key, None)
    if not columns:
        raise ConversionError(ERR_INVALID_INPUT, "The input has no records to convert to CSV.")

    with dst.open("w", encoding="utf-8", newline="") as fh:
        writer = csv.DictWriter(fh, fieldnames=list(columns), restval="", extrasaction="ignore")
        writer.writeheader()
        for record in _read_records(src, src_fmt):
            writer.writerow(_flatten(record))


def _write_xml(records: Iterator[Any], dst: Path) -> None:
    with dst.open("wb") as fh:
        fh.write(b'<?xml version="1.0" encoding="UTF-8"?>\n')
        fh.write(f"<{ROOT_TAG}>\n".encode())
        for record in records:
            # xmltodict emits a single root key per call, so wrap each record as an <item> element.
            fragment = xmltodict.unparse({ITEM_TAG: _xml_safe(record)}, full_document=False, pretty=True)
            fh.write(fragment.encode("utf-8"))
            fh.write(b"\n")
        fh.write(f"</{ROOT_TAG}>\n".encode())


def _xml_safe(value: Any) -> Any:
    """xmltodict needs string keys and no None/bytes values; coerce anything else."""
    if isinstance(value, dict):
        return {str(k): _xml_safe(v) for k, v in value.items()}
    if isinstance(value, list):
        return [_xml_safe(v) for v in value]
    if value is None:
        return None
    if isinstance(value, bool):
        return "true" if value else "false"
    if isinstance(value, bytes):
        return value.decode("utf-8", "replace")
    if isinstance(value, (int, float, Decimal)):
        return str(value)
    if isinstance(value, str):
        return value
    # Other BSON types (ObjectId, datetime, ...) are rendered in their extended-JSON text form.
    return json.dumps(json_util.default(value), default=str)
