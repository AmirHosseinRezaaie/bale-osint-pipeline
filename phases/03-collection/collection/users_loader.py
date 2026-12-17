"""Load the list of target usernames from a file (any size) or Phase 02."""
from __future__ import annotations

import csv
import re
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

from .input_loader import InputFileError, Phase2Input
from .service import normalize_username


@dataclass
class RejectedRow:
    row_number: int
    raw_value: str
    reason_code: str


@dataclass
class LoadedUsers:
    path: Path
    usernames: list[str]
    rejected: list[RejectedRow] = field(default_factory=list)

    @property
    def count(self) -> int:
        return len(self.usernames)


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


def _dedupe(rows: list[tuple[int, str]]) -> tuple[list[str], list[RejectedRow]]:
    usernames: list[str] = []
    rejected: list[RejectedRow] = []
    seen: set[str] = set()
    for row_number, raw in rows:
        try:
            username = normalize_username(raw)
        except ValueError:
            rejected.append(RejectedRow(row_number, raw, _invalid_reason(raw)))
            continue
        key = username.casefold()
        if key in seen:
            rejected.append(RejectedRow(row_number, raw, "duplicate_username"))
            continue
        seen.add(key)
        usernames.append(username)
    return usernames, rejected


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
        raise InputFileError("Users file must be UTF-8 encoded.") from exc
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
            rows: list[tuple[int, str]] = []
            if has_header:
                headers = [item.strip().lstrip("\ufeff").casefold() for item in first]
                wanted = column.casefold()
                if wanted not in headers:
                    raise InputFileError(f"Users CSV does not contain the '{column}' column.")
                index = headers.index(wanted)
            else:
                index = 0
                value = first[index].strip() if len(first) > index else ""
                if value:
                    rows.append((1, value))
            for row_number, row in enumerate(reader, 2):
                value = row[index].strip() if len(row) > index else ""
                if value:
                    rows.append((row_number, value))
            return rows
    except InputFileError:
        raise
    except UnicodeError as exc:
        raise InputFileError("Users file must be UTF-8 encoded.") from exc
    except csv.Error as exc:
        raise InputFileError("Invalid users CSV structure.") from exc


def _read_xlsx(path: Path, column: str, sheet_name: str, has_header: bool) -> list[tuple[int, str]]:
    try:
        from openpyxl import load_workbook
    except ImportError as exc:
        raise InputFileError("Install openpyxl to read XLSX users files.") from exc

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
        rows: list[tuple[int, str]] = []
        if has_header:
            headers = [str(item or "").strip().casefold() for item in first]
            wanted = column.casefold()
            if wanted not in headers:
                raise InputFileError(f"XLSX users file does not contain the '{column}' column.")
            index = headers.index(wanted)
        else:
            index = 0
            value = str(first[index] or "").strip() if len(first) > index else ""
            if value:
                rows.append((1, value))
        for row_number, row in enumerate(iterator, 2):
            value = str(row[index] or "").strip() if len(row) > index else ""
            if value:
                rows.append((row_number, value))
        return rows
    except InputFileError:
        raise
    except Exception as exc:  # noqa: BLE001 - parser boundary
        raise InputFileError(f"Could not read XLSX users file ({type(exc).__name__}).") from exc
    finally:
        if workbook is not None:
            workbook.close()


def load_users_file(
    path: Path,
    *,
    column: str = "username",
    has_header: bool = True,
    sheet_name: str = "",
) -> LoadedUsers:
    """Read a file with one target username per row (TXT/CSV/XLSX)."""
    path = path.expanduser().resolve()
    if not path.is_file():
        raise InputFileError("Users file was not found. Check USERS_FILE or use --users-file.")

    suffix = path.suffix.lower().lstrip(".")
    if suffix == "txt":
        rows = _read_txt(path)
    elif suffix == "csv":
        rows = _read_csv(path, column, has_header)
    elif suffix == "xlsx":
        rows = _read_xlsx(path, column, sheet_name, has_header)
    else:
        raise InputFileError("Users file must be .txt, .csv or .xlsx.")

    usernames, rejected = _dedupe(rows)
    if not usernames and not rejected:
        raise InputFileError("Users file contains no usernames.")
    return LoadedUsers(path=path, usernames=usernames, rejected=rejected)


def phase2_usernames(source: Phase2Input) -> list[str]:
    """Every successful username from the Phase 02 export, in file order."""
    return [record.username for record in source.users]


def merge_usernames(*groups: list[str]) -> list[str]:
    """Union multiple username lists, preserving first-seen order."""
    ordered: list[str] = []
    seen: set[str] = set()
    for group in groups:
        for value in group:
            key = value.casefold()
            if key in seen:
                continue
            seen.add(key)
            ordered.append(value)
    return ordered
