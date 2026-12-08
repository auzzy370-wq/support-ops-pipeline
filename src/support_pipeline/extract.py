"""Extract stage: read raw exports from each support tool into DataFrames."""

from __future__ import annotations

import json
from dataclasses import dataclass
from pathlib import Path

import pandas as pd


@dataclass
class RawBatch:
    source: str
    path: Path
    frame: pd.DataFrame

    @property
    def row_count(self) -> int:
        return len(self.frame)


def read_zendesk(path: Path) -> RawBatch:
    # Keep everything as strings; type conversion happens in transform with validation.
    return RawBatch("zendesk", path, pd.read_csv(path, dtype=str, keep_default_na=False))


def read_freshdesk(path: Path) -> RawBatch:
    return RawBatch("freshdesk", path, pd.read_csv(path, dtype=str, keep_default_na=False))


def read_intercom(path: Path) -> RawBatch:
    rows = []
    with path.open() as f:
        for line_no, line in enumerate(f, start=1):
            line = line.strip()
            if not line:
                continue
            try:
                rows.append(json.loads(line))
            except json.JSONDecodeError:
                rows.append({"_malformed_line": line_no})
    return RawBatch("intercom", path, pd.DataFrame(rows))


READERS = {
    "zendesk": ("zendesk_export.csv", read_zendesk),
    "freshdesk": ("freshdesk_export.csv", read_freshdesk),
    "intercom": ("intercom_export.jsonl", read_intercom),
}


def extract_all(input_dir: Path) -> list[RawBatch]:
    batches = []
    for filename, reader in READERS.values():
        path = input_dir / filename
        if path.exists():
            batches.append(reader(path))
    if not batches:
        raise FileNotFoundError(f"No known export files found in {input_dir}")
    return batches
