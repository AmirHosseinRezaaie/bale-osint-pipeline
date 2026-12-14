"""Load and validate batch targets from TXT, CSV and XLSX files."""
from __future__ import annotations

import csv
import hashlib
from dataclasses import dataclass
from pathlib import Path
from typing import Any

from .service import normalize_username


@dataclass
class InputRecord:
    row_number: int
    raw_value: str
    username: str | None
    status: str = "pending"
    reason_code: str | None = None
    duplicate_of: int | None = None


@dataclass
class LoadedInput:
    path: Path
    format: str
    sha256: str
    records: list[InputRecord]


class InputFileError(RuntimeError):
    """The configured input file cannot be parsed safely."""


def _format_for(path: Path, configured: str) -> str:
    value = configured.lower()
    if value == "auto":
        value = path.suffix.lower().lstrip(".")
    if value not in {"txt", "csv", "xlsx"}:
        raise InputFileError("Unsupported input format. Use TXT, CSV or XLSX.")
    return value


def _cell_text(value: Any) -> str:
    if value is None:
        return ""
    return str(value).strip()


def _invalid_reason(value: str) -> str:
    candidate = value.strip()
    if candidate.startswith(("http://", "https://", "ble.ir/", "www.")):
        return "profile_url_not_supported"
    if candidate.startswith("@@"):
        return "invalid_at_prefix"
    candidate = candidate[1:] if candidate.startswith("@") else candidate
    if len(candidate) < 3:
        return "username_too_short"
    return "invalid_username_characters"


def _read_txt(path: Path) -> list[tuple[int, str]]:
    rows: list[tuple[int, str]] = []
    try:
        with path.open("r", encoding="utf-8-sig") as handle:
            for line_number, raw in enumerate(handle, 1):
                value = raw.strip()
                if not value or value.startswith("#"):
                    continue
                rows.append((line_number, value))
    except UnicodeError as exc:
            raise InputFileError("TXT input must be UTF-8 encoded.") from exc
    return rows


def _read_csv(path: Path, column: str, has_header: bool) -> list[tuple[int, str]]:
    try:
        with path.open("r", encoding="utf-8-sig", newline="") as handle:
            sample = handle.read(8192)
            handle.seek(0)
            try:
                dialect = csv.Sniffer().sniff(sample, delimiters=",;\t|")
            except csv.Error:
                dialect = csv.excel
            reader = csv.reader(handle, dialect)
            first = next(reader, None)
            if first is None:
                return []
            if has_header:
                headers = [_cell_text(item).lstrip("\ufeff").casefold() for item in first]
                wanted = column.casefold()
                if wanted not in headers:
                    raise InputFileError(f"CSV header does not contain the '{column}' column.")
                index = headers.index(wanted)
                start_line = 2
            else:
                index = 0
                start_line = 2
                # The first row is data when no header is configured.
                first_value = _cell_text(first[index]) if len(first) > index else ""
                rows = [(1, first_value)] if first_value else []
            if has_header:
                rows = []
            for row_number, row in enumerate(reader, start_line):
                value = _cell_text(row[index]) if len(row) > index else ""
                if value:
                    rows.append((row_number, value))
            return rows
    except UnicodeError as exc:
        raise InputFileError("CSV input must be UTF-8 encoded.") from exc
    except csv.Error as exc:
        raise InputFileError("Invalid CSV structure.") from exc


def _read_xlsx(path: Path, column: str, sheet_name: str, has_header: bool) -> list[tuple[int, str]]:
    try:
        from openpyxl import load_workbook
    except ImportError as exc:
        raise InputFileError("Install openpyxl to read XLSX files.") from exc

    workbook = None
    try:
        workbook = load_workbook(path, read_only=True, data_only=True)
        if sheet_name:
            if sheet_name not in workbook.sheetnames:
                raise InputFileError(f"XLSX sheet '{sheet_name}' was not found.")
            sheet = workbook[sheet_name]
        else:
            sheet = workbook.active
        iterator = sheet.iter_rows(values_only=True)
        first = next(iterator, None)
        if first is None:
            return []
        if has_header:
            headers = [_cell_text(item).casefold() for item in first]
            wanted = column.casefold()
            if wanted not in headers:
                raise InputFileError(f"XLSX header does not contain the '{column}' column.")
            index = headers.index(wanted)
            rows: list[tuple[int, str]] = []
            start_row = 2
        else:
            index = 0
            first_value = _cell_text(first[index]) if len(first) > index else ""
            rows = [(1, first_value)] if first_value else []
            start_row = 2
        for row_number, row in enumerate(iterator, start_row):
            value = _cell_text(row[index]) if len(row) > index else ""
            if value:
                rows.append((row_number, value))
        return rows
    except InputFileError:
        raise
    except Exception as exc:  # noqa: BLE001 - parser boundary; do not expose workbook internals
        raise InputFileError(f"Could not read XLSX input ({type(exc).__name__}).") from exc
    finally:
        if workbook is not None:
            workbook.close()


def load_input_file(
    path: Path,
    input_format: str = "auto",
    column: str = "username",
    sheet_name: str = "",
    has_header: bool = True,
) -> LoadedInput:
    path = path.expanduser().resolve()
    if not path.is_file():
        raise InputFileError("Input file was not found. Check INPUT_FILE.")
    fmt = _format_for(path, input_format)
    hasher = hashlib.sha256()
    with path.open("rb") as source_file:
        for chunk in iter(lambda: source_file.read(1024 * 1024), b""):
            hasher.update(chunk)
    digest = hasher.hexdigest()
    if fmt == "txt":
        raw_rows = _read_txt(path)
    elif fmt == "csv":
        raw_rows = _read_csv(path, column, has_header)
    else:
        raw_rows = _read_xlsx(path, column, sheet_name, has_header)

    records: list[InputRecord] = []
    seen: dict[str, int] = {}
    for row_number, raw_value in raw_rows:
        try:
            username = normalize_username(raw_value)
        except ValueError:
            records.append(InputRecord(row_number, raw_value, None, "rejected", _invalid_reason(raw_value)))
            continue
        key = username.casefold()
        if key in seen:
            records.append(InputRecord(row_number, raw_value, username, "duplicate", "duplicate_username", seen[key]))
            continue
        seen[key] = row_number
        records.append(InputRecord(row_number, raw_value, username))
    return LoadedInput(path, fmt, digest, records)
