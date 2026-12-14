"""Write batch results and rejected-input files in safe, reusable formats."""
from __future__ import annotations

import csv
import json
import os
from pathlib import Path
from typing import Any

from .input_loader import LoadedInput

REJECTION_LABELS = {
    "profile_url_not_supported": "Profile URLs are not supported; provide a username.",
    "invalid_at_prefix": "The username has an invalid @ prefix.",
    "username_too_short": "The username is shorter than the minimum length.",
    "invalid_username_characters": "The username contains unsupported characters.",
    "user_not_found": "No exact matching Bale profile was found.",
    "ambiguous_user": "Bale returned multiple exact profile matches.",
}


def _atomic_text(path: Path, content: str) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    temporary = path.with_name(path.name + f".{os.getpid()}.tmp")
    temporary.write_text(content, encoding="utf-8", newline="\n")
    os.replace(temporary, path)
    try:
        os.chmod(path, 0o600)
    except OSError:
        pass


def _write_retry_input(
    source: LoadedInput,
    rejected: list[dict[str, Any]],
    output_dir: Path,
    *,
    has_header: bool,
    sheet_name: str,
) -> Path:
    path = output_dir / f"rejected_retry.{source.format}"
    wanted_rows = {int(item["row_number"]) for item in rejected}

    if source.format == "txt":
        values = [str(item.get("input_value") or item.get("username") or "") for item in rejected]
        _atomic_text(path, "".join(f"{value}\n" for value in values))
        return path

    if source.format == "csv":
        with source.path.open("r", encoding="utf-8-sig", newline="") as handle:
            sample = handle.read(8192)
            handle.seek(0)
            try:
                dialect = csv.Sniffer().sniff(sample, delimiters=",;\t|")
            except csv.Error:
                dialect = csv.excel
            reader = csv.reader(handle, dialect)
            rows = list(reader)
        selected = []
        for row_number, row in enumerate(rows, 1):
            if has_header and row_number == 1:
                selected.append(row)
            elif row_number in wanted_rows:
                selected.append(row)
        path.parent.mkdir(parents=True, exist_ok=True)
        temporary = path.with_name(path.name + f".{os.getpid()}.tmp")
        with temporary.open("w", encoding="utf-8", newline="") as handle:
            writer = csv.writer(handle, dialect)
            writer.writerows(selected)
        os.replace(temporary, path)
        try:
            os.chmod(path, 0o600)
        except OSError:
            pass
        return path

    from openpyxl import load_workbook

    workbook = load_workbook(source.path)
    try:
        sheet = workbook[sheet_name] if sheet_name else workbook.active
        first_data_row = 2 if has_header else 1
        for row_number in range(sheet.max_row, first_data_row - 1, -1):
            if row_number not in wanted_rows:
                sheet.delete_rows(row_number, 1)
        path.parent.mkdir(parents=True, exist_ok=True)
        temporary = path.with_name(path.name + f".{os.getpid()}.tmp")
        workbook.save(temporary)
        os.replace(temporary, path)
        try:
            os.chmod(path, 0o600)
        except OSError:
            pass
    finally:
        workbook.close()
    return path


def write_batch_outputs(
    source: LoadedInput,
    checkpoint: Any,
    output_dir: Path,
    *,
    has_header: bool = True,
    sheet_name: str = "",
) -> dict[str, Path]:
    """Export successful group details and two rejected-target reports."""
    records = checkpoint.payload["records"]
    successful = [
        {"row_number": item["row_number"], "username": item["username"], "result": item["result"]}
        for item in records
        if item.get("status") == "success" and item.get("result") is not None
    ]
    rejected = [item for item in records if item.get("status") == "rejected"]

    results_path = output_dir / "common_groups.json"
    reasons_path = output_dir / "rejected_with_reasons.csv"
    retry_path = output_dir / f"rejected_retry.{source.format}"
    if any(path.resolve() == source.path.resolve() for path in (results_path, reasons_path, retry_path)):
        raise ValueError("An export path would overwrite the source input file.")
    _atomic_text(results_path, json.dumps({
        "source_file": source.path.name,
        "source_format": source.format,
        "total_successful_users": len(successful),
        "total_groups": sum(len(item["result"].get("groups", [])) for item in successful),
        "results": successful,
    }, ensure_ascii=False, indent=2) + "\n")

    import io

    buffer = io.StringIO(newline="")
    writer = csv.writer(buffer)
    writer.writerow(["row_number", "input_value", "username", "reason_code", "reason"])
    for item in rejected:
        code = str(item.get("reason_code") or "unknown")
        writer.writerow([
            item.get("row_number"), item.get("input_value") or item.get("username") or "",
            item.get("username") or "", code, REJECTION_LABELS.get(code, "Rejected by validation or lookup."),
        ])
    _atomic_text(reasons_path, buffer.getvalue())

    retry_path = _write_retry_input(
        source, rejected, output_dir, has_header=has_header, sheet_name=sheet_name
    )
    return {"results": results_path, "rejected_with_reasons": reasons_path, "rejected_retry": retry_path}
