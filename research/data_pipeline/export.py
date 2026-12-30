"""Deterministic Contract 1 raw CSV exporter (date,ticker,open,high,low,close,volume).

Enforces:
- Exact 7-column Contract 1 header
- ISO YYYY-MM-DD dates, UTF-8 encoding, LF line endings
- Exact plain-decimal serialization (no scientific notation, no silent rounding)
- Signed int64 volume serialization
- Deterministic sorting and unique (date, ticker) keys
- Atomic temp-file write + os.replace()
- Explicit rejection of quarantined identities (AFFLE, NAVA, VBL)

These exports are RAW unadjusted prices only — never certified adjusted data.
"""

from __future__ import annotations

from datetime import date
from decimal import Decimal
import hashlib
import os
from pathlib import Path
import tempfile

from research.data_pipeline.storage import RawPriceStorageRow, _validate_and_sort


CONTRACT_1_HEADER = "date,ticker,open,high,low,close,volume"


def _format_plain_decimal(val: Decimal) -> str:
    """Format finite Decimal without scientific notation or silent rounding."""
    if type(val) is not Decimal or not val.is_finite():
        raise ValueError(f"invalid Decimal for CSV export: {val!r}")
    s = format(val, "f")
    return s


def export_contract1_csv(
    rows: list[RawPriceStorageRow] | tuple[RawPriceStorageRow, ...],
    dest: Path,
) -> tuple[str, int, int]:
    """Atomically export validated raw rows to Contract 1 CSV.

    Returns ``(sha256, byte_size, row_count)``.
    """
    ordered = _validate_and_sort(rows)
    lines = [CONTRACT_1_HEADER]
    for r in ordered:
        lines.append(
            f"{r.trading_date.isoformat()},{r.universe_ticker},"
            f"{_format_plain_decimal(r.open)},{_format_plain_decimal(r.high)},"
            f"{_format_plain_decimal(r.low)},{_format_plain_decimal(r.close)},{r.volume}"
        )
    content = ("\n".join(lines) + "\n").encode("utf-8")

    dest = Path(dest)
    dest.parent.mkdir(parents=True, exist_ok=True)
    fd, tmp_name = tempfile.mkstemp(prefix=".prices-", suffix=".csv.part", dir=dest.parent)
    os.close(fd)
    tmp_path = Path(tmp_name)
    try:
        tmp_path.write_bytes(content)
        os.replace(tmp_path, dest)
    except Exception:
        if tmp_path.exists():
            tmp_path.unlink()
        raise
    return hashlib.sha256(content).hexdigest(), len(content), len(ordered)
