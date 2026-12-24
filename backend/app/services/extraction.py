import csv
import io
import json
import zipfile
from pathlib import Path
from typing import Any

import pymupdf as fitz
import pandas as pd
from openpyxl import load_workbook


class DocumentExtractionError(ValueError):
    pass


def _clean_value(value: Any) -> Any:
    if value is None or (not isinstance(value, (list, dict)) and pd.isna(value)):
        return None
    if hasattr(value, "isoformat"):
        return value.isoformat()
    if hasattr(value, "item"):
        return value.item()
    return value


def _preview(value: str, limit: int = 4000) -> str:
    return value[:limit]


def extract_pdf(path: Path) -> dict[str, Any]:
    try:
        with fitz.open(stream=path.read_bytes(), filetype="pdf") as document:
            if document.is_encrypted:
                raise DocumentExtractionError("Password-protected PDFs are not supported.")
            pages = [
                {"page_number": number, "text": page.get_text("text")}
                for number, page in enumerate(document, start=1)
            ]
            text = "\n\n".join(page["text"] for page in pages).strip()
            if not pages or not text:
                raise DocumentExtractionError("The PDF contains no extractable text.")
            metadata = document.metadata or {}
    except DocumentExtractionError:
        raise
    except Exception as exc:
        raise DocumentExtractionError("The PDF is corrupted or cannot be read.") from exc
    return {
        "file_type": "pdf",
        "page_count": len(pages),
        "metadata": {key: value for key, value in metadata.items() if value},
        "pages": pages,
        "text_preview": _preview(text),
    }


def _sheet_content(worksheet: Any) -> dict[str, Any]:
    raw_rows = list(worksheet.iter_rows(values_only=True))
    nonempty_rows = [index for index, row in enumerate(raw_rows) if any(value is not None for value in row)]
    if not nonempty_rows:
        return {"name": worksheet.title, "columns": [], "rows": [], "row_count": 0, "data_types": {}}

    header_index = nonempty_rows[0]
    raw_headers = raw_rows[header_index]
    width = max((len(raw_rows[index]) for index in nonempty_rows), default=0)
    columns = [str(raw_headers[index]).strip() if index < len(raw_headers) and raw_headers[index] is not None else f"Column {index + 1}" for index in range(width)]
    rows: list[dict[str, Any]] = []
    pandas_rows: list[list[Any]] = []
    for row_index in nonempty_rows:
        if row_index == header_index:
            continue
        row = list(raw_rows[row_index]) + [None] * (width - len(raw_rows[row_index]))
        values = [_clean_value(value) for value in row[:width]]
        if all(value is None for value in values):
            continue
        cell_values = {worksheet.cell(row=row_index + 1, column=column_index + 1).coordinate: value for column_index, value in enumerate(values)}
        rows.append({"row_number": row_index + 1, "values": values, "cells": cell_values})
        pandas_rows.append(values)
    frame = pd.DataFrame(pandas_rows, columns=columns)
    return {
        "name": worksheet.title,
        "columns": columns,
        "rows": rows,
        "row_count": len(rows),
        "data_types": {str(column): str(dtype) for column, dtype in frame.dtypes.items()},
    }


def extract_excel(path: Path) -> dict[str, Any]:
    try:
        if not zipfile.is_zipfile(path):
            raise DocumentExtractionError("The XLSX file is not a valid Excel workbook.")
        with zipfile.ZipFile(path) as archive:
            names = set(archive.namelist())
            if "[Content_Types].xml" not in names or "xl/workbook.xml" not in names:
                raise DocumentExtractionError("The XLSX file is not a valid Excel workbook.")
        with path.open("rb") as source:
            workbook = load_workbook(source, read_only=True, data_only=True)
            sheets = [_sheet_content(worksheet) for worksheet in workbook.worksheets]
            workbook.close()
    except DocumentExtractionError:
        raise
    except Exception as exc:
        raise DocumentExtractionError("The Excel workbook is corrupted or cannot be read.") from exc
    if not sheets or not any(sheet["rows"] for sheet in sheets):
        raise DocumentExtractionError("The workbook contains no non-empty worksheet rows.")
    lines = []
    for sheet in sheets:
        lines.append(f"Worksheet: {sheet['name']}\nColumns: {', '.join(sheet['columns'])}")
        lines.extend(f"Row {row['row_number']}: {json.dumps(row['values'], ensure_ascii=False)}" for row in sheet["rows"])
    return {
        "file_type": "xlsx",
        "worksheet_count": len(sheets),
        "worksheets": sheets,
        "text_preview": _preview("\n".join(lines)),
    }


def extract_csv(path: Path) -> dict[str, Any]:
    try:
        raw = path.read_bytes()
        if not raw or b"\x00" in raw:
            raise DocumentExtractionError("The CSV file is empty or contains invalid binary data.")
        try:
            content = raw.decode("utf-8-sig")
        except UnicodeDecodeError:
            content = raw.decode("cp1252")
        try:
            dialect = csv.Sniffer().sniff(content[:8192], delimiters=",;\t|")
        except csv.Error:
            dialect = csv.excel
        frame = pd.read_csv(io.StringIO(content), sep=dialect.delimiter, on_bad_lines="error")
    except DocumentExtractionError:
        raise
    except (pd.errors.EmptyDataError, pd.errors.ParserError, UnicodeDecodeError, csv.Error) as exc:
        raise DocumentExtractionError("The CSV is empty or malformed and could not be parsed.") from exc
    except Exception as exc:
        raise DocumentExtractionError("The CSV file could not be read.") from exc
    if len(frame.columns) == 0 or len(frame.index) == 0:
        raise DocumentExtractionError("The CSV must contain a header and at least one data row.")
    columns = [str(column) for column in frame.columns]
    records = []
    for index, row in frame.iterrows():
        values = [_clean_value(value) for value in row.tolist()]
        records.append({"row_number": int(index) + 2, "values": values, "cells": dict(zip(columns, values))})
    lines = [", ".join(columns)]
    lines.extend(f"Row {row['row_number']}: {json.dumps(row['values'], ensure_ascii=False)}" for row in records)
    return {
        "file_type": "csv",
        "row_count": len(records),
        "columns": columns,
        "data_types": {str(column): str(dtype) for column, dtype in frame.dtypes.items()},
        "rows": records,
        "text_preview": _preview("\n".join(lines)),
    }


def extract_document(path: Path, extension: str) -> dict[str, Any]:
    if extension == ".pdf":
        return extract_pdf(path)
    if extension == ".xlsx":
        return extract_excel(path)
    if extension == ".csv":
        return extract_csv(path)
    raise DocumentExtractionError("Only PDF, XLSX and CSV documents are supported.")
