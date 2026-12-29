"""Offline, streaming NSE BhavCopy normalization engine.

Converts validated legacy (< 2024-07-08) and UDiFF (>= 2024-07-08) raw
BhavCopy ZIP archives into deterministic, exact-Decimal canonical records with
strict row-level accounting:

    source_rows == accepted_rows + rejected_rows + excluded_rows

Does NOT perform universe filtering, ticker/ISIN remapping, corporate-action
adjustments, Parquet storage, or final Contract 1 CSV export.
"""

from __future__ import annotations

import argparse
from collections import Counter
import csv
from dataclasses import dataclass
from datetime import date
from decimal import Decimal, InvalidOperation
from enum import Enum
import hashlib
import io
import json
import logging
from pathlib import Path
import re
import sys
from time import perf_counter
import zipfile

from research.data_pipeline.bhavcopy import (
    ArchiveFormat,
    DEFAULT_RAW_DIR,
    LEGACY_REQUIRED_COLUMNS,
    ManifestStore,
    UDIFF_REQUIRED_COLUMNS,
    _parse_iso_date,
    _parse_legacy_date,
    validate_archive,
)
from research.data_pipeline.trading_calendar import TradingCalendar


logger = logging.getLogger(__name__)

CANONICAL_SCHEMA_VERSION = 1
_ISIN_RE = re.compile(r"^[A-Z]{2}[A-Z0-9]{9}[0-9]$")
_ASCII_DECIMAL_RE = re.compile(r"\A[0-9]+(?:\.[0-9]+)?\Z")
_MAX_DECIMAL_ABS = Decimal("1e15")
_MAX_INT_VALUE = 10**15
_MAX_NUMERIC_LEN = 40
_ELIGIBLE_SERIES = "EQ"
_ELIGIBLE_UDIFF_INST_TYPE = "STK"
_TRUSTED_MANIFEST_STATUSES = frozenset({"downloaded", "cache_hit", "recovered"})


class IssueCategory(str, Enum):
    FATAL_ARCHIVE = "fatal_archive"
    ROW_ERROR = "row_error"
    INELIGIBLE_INSTRUMENT = "ineligible_instrument"
    UNUSUAL_VALID = "unusual_valid"
    INFO = "info"


@dataclass(frozen=True)
class NormalizedRecord:
    date: date
    historical_symbol: str
    series: str
    isin: str
    open: Decimal
    high: Decimal
    low: Decimal
    close: Decimal
    volume: int
    previous_close: Decimal | None
    source_format: str
    source_archive: str
    source_archive_sha256: str
    source_row_number: int
    instrument_id: str | None = None
    instrument_type: str | None = None
    traded_value: Decimal | None = None
    total_trades: int | None = None


@dataclass(frozen=True)
class NormalizationIssue:
    category: IssueCategory
    code: str
    message: str
    source_archive: str
    source_row_number: int | None = None
    historical_symbol: str | None = None
    series: str | None = None
    isin: str | None = None


@dataclass(frozen=True)
class ArchiveNormalizationResult:
    target_date: date
    source_format: str
    source_archive: str
    source_archive_sha256: str
    source_rows: int
    accepted_rows: int
    rejected_rows: int
    excluded_rows: int
    series_distribution: dict[str, int]
    issue_counts: dict[str, int]
    issues: tuple[NormalizationIssue, ...]
    records: tuple[NormalizedRecord, ...]
    elapsed_seconds: float
    fatal_error: str | None = None

    @property
    def ok(self) -> bool:
        return (
            self.fatal_error is None
            and self.source_rows == self.accepted_rows + self.rejected_rows + self.excluded_rows
        )


def _parse_decimal(raw: str | None, field: str, allow_blank: bool = False) -> Decimal | None:
    text = (raw or "").strip()
    if not text:
        if allow_blank:
            return None
        raise ValueError(f"missing {field}")
    if len(text) > _MAX_NUMERIC_LEN:
        raise ValueError(f"numeric string too long for {field}")
    if not _ASCII_DECIMAL_RE.match(text):
        raise ValueError(f"invalid decimal for {field}: {text!r}")
    try:
        val = Decimal(text)
    except InvalidOperation as exc:
        raise ValueError(f"invalid decimal for {field}: {text!r}") from exc
    if not val.is_finite():
        raise ValueError(f"non-finite value for {field}: {text!r}")
    if val < 0:
        raise ValueError(f"negative value for {field}: {text!r}")
    if val > _MAX_DECIMAL_ABS:
        raise ValueError(f"overflow for {field}: {text!r}")
    return val


def _parse_non_negative_int(raw: str | None, field: str, allow_blank: bool = False) -> int | None:
    text = (raw or "").strip()
    if not text:
        if allow_blank:
            return None
        raise ValueError(f"missing {field}")
    if len(text) > _MAX_NUMERIC_LEN:
        raise ValueError(f"numeric string too long for {field}")
    if not text.isascii() or not text.isdigit():
        raise ValueError(f"invalid integer for {field}: {text!r}")
    val = int(text)
    if val > _MAX_INT_VALUE:
        raise ValueError(f"overflow for {field}: {text!r}")
    return val


def _normalize_row(
    row: dict[str, str | None],
    row_number: int,
    target_date: date,
    source_format: ArchiveFormat,
    source_archive: str,
    source_sha256: str,
) -> tuple[NormalizedRecord | None, str | None, NormalizationIssue | None]:
    """Validate and map one CSV row. Returns (record, outcome, issue).

    outcome is one of: ``"accepted"``, ``"excluded"``, ``"rejected"``.
    """
    if source_format is ArchiveFormat.LEGACY:
        raw_dt = (row.get("TIMESTAMP") or "").strip()
        sym = (row.get("SYMBOL") or "").strip()
        series = (row.get("SERIES") or "").strip()
        isin = (row.get("ISIN") or "").strip()
        raw_o, raw_h, raw_l, raw_c = row.get("OPEN"), row.get("HIGH"), row.get("LOW"), row.get("CLOSE")
        raw_vol, raw_prev = row.get("TOTTRDQTY"), row.get("PREVCLOSE")
        raw_val, raw_trades = row.get("TOTTRDVAL"), row.get("TOTALTRADES")
        inst_id, inst_type = None, None
    else:
        raw_dt = (row.get("TradDt") or "").strip()
        sym = (row.get("TckrSymb") or "").strip()
        series = (row.get("SctySrs") or "").strip()
        isin = (row.get("ISIN") or "").strip()
        raw_o, raw_h, raw_l, raw_c = row.get("OpnPric"), row.get("HghPric"), row.get("LwPric"), row.get("ClsPric")
        raw_vol, raw_prev = row.get("TtlTradgVol"), row.get("PrvsClsgPric")
        raw_val, raw_trades = row.get("TtlTrfVal"), row.get("TtlNbOfTxsExctd")
        inst_id = (row.get("FinInstrmId") or "").strip() or None
        inst_type = (row.get("FinInstrmTp") or "").strip() or None

    def reject(code: str, msg: str) -> tuple[None, str, NormalizationIssue]:
        return (
            None,
            "rejected",
            NormalizationIssue(
                category=IssueCategory.ROW_ERROR,
                code=code,
                message=msg,
                source_archive=source_archive,
                source_row_number=row_number,
                historical_symbol=sym or None,
                series=series or None,
                isin=isin or None,
            ),
        )

    if None in row or any(k is None for k in row):
        return reject("malformed_row", "Inconsistent CSV row width")

    # Date check
    try:
        parsed_dt = (
            _parse_legacy_date(raw_dt)
            if source_format is ArchiveFormat.LEGACY
            else _parse_iso_date(raw_dt)
        )
    except ValueError as exc:
        return reject("invalid_date", str(exc))
    if parsed_dt != target_date:
        return reject("date_mismatch", f"Row date {parsed_dt} != expected {target_date}")

    # Symbol / series / ISIN checks
    if not sym:
        return reject("missing_symbol", "Blank historical symbol")
    if not series:
        return reject("missing_series", "Blank security series")

    # Instrument eligibility check BEFORE ISIN strictness so non-EQ series are accounted as excluded
    if source_format is ArchiveFormat.UDIFF and inst_type is not None and inst_type != _ELIGIBLE_UDIFF_INST_TYPE:
        return (
            None,
            "excluded",
            NormalizationIssue(
                category=IssueCategory.INELIGIBLE_INSTRUMENT,
                code="non_equity_instrument_type",
                message=f"Excluded UDiFF FinInstrmTp={inst_type!r}",
                source_archive=source_archive,
                source_row_number=row_number,
                historical_symbol=sym,
                series=series,
                isin=isin or None,
            ),
        )
    if series != _ELIGIBLE_SERIES:
        return (
            None,
            "excluded",
            NormalizationIssue(
                category=IssueCategory.INELIGIBLE_INSTRUMENT,
                code="non_eq_series",
                message=f"Excluded non-EQ series={series!r}",
                source_archive=source_archive,
                source_row_number=row_number,
                historical_symbol=sym,
                series=series,
                isin=isin or None,
            ),
        )

    if not isin or not _ISIN_RE.match(isin):
        return reject("invalid_isin", f"Missing or malformed ISIN: {isin!r}")

    # Exact Decimal prices and integer volume
    try:
        open_p = _parse_decimal(raw_o, "open")
        high_p = _parse_decimal(raw_h, "high")
        low_p = _parse_decimal(raw_l, "low")
        close_p = _parse_decimal(raw_c, "close")
        prev_p = _parse_decimal(raw_prev, "previous_close", allow_blank=True)
        volume = _parse_non_negative_int(raw_vol, "volume")
        traded_val = _parse_decimal(raw_val, "traded_value", allow_blank=True)
        total_trades = _parse_non_negative_int(raw_trades, "total_trades", allow_blank=True)
    except ValueError as exc:
        return reject("invalid_numeric", str(exc))

    assert open_p is not None and high_p is not None and low_p is not None and close_p is not None and volume is not None

    # OHLC consistency
    if high_p < low_p or high_p < open_p or high_p < close_p or low_p > open_p or low_p > close_p:
        return reject(
            "invalid_ohlc",
            f"OHLC invariant violated: O={open_p} H={high_p} L={low_p} C={close_p}",
        )

    unusual: NormalizationIssue | None = None
    if volume == 0:
        unusual = NormalizationIssue(
            category=IssueCategory.UNUSUAL_VALID,
            code="zero_volume",
            message="Valid EQ record with zero traded volume",
            source_archive=source_archive,
            source_row_number=row_number,
            historical_symbol=sym,
            series=series,
            isin=isin,
        )
    elif open_p == 0 or high_p == 0 or low_p == 0 or close_p == 0:
        unusual = NormalizationIssue(
            category=IssueCategory.UNUSUAL_VALID,
            code="zero_price",
            message="Valid EQ record containing a zero price field",
            source_archive=source_archive,
            source_row_number=row_number,
            historical_symbol=sym,
            series=series,
            isin=isin,
        )

    rec = NormalizedRecord(
        date=parsed_dt,
        historical_symbol=sym,
        series=series,
        isin=isin,
        open=open_p,
        high=high_p,
        low=low_p,
        close=close_p,
        volume=volume,
        previous_close=prev_p,
        source_format=source_format.value,
        source_archive=source_archive,
        source_archive_sha256=source_sha256,
        source_row_number=row_number,
        instrument_id=inst_id,
        instrument_type=inst_type,
        traded_value=traded_val,
        total_trades=total_trades,
    )
    return rec, "accepted", unusual


def normalize_archive_bytes(
    data: bytes,
    target_date: date,
    source_format: ArchiveFormat,
    source_archive: str,
    expected_sha256: str | None = None,
) -> ArchiveNormalizationResult:
    """Validate and stream-normalize one BhavCopy ZIP payload."""
    t0 = perf_counter()
    actual_sha = hashlib.sha256(data).hexdigest()

    def fatal(code: str, msg: str) -> ArchiveNormalizationResult:
        issue = NormalizationIssue(IssueCategory.FATAL_ARCHIVE, code, msg, source_archive)
        return ArchiveNormalizationResult(
            target_date=target_date,
            source_format=source_format.value,
            source_archive=source_archive,
            source_archive_sha256=actual_sha,
            source_rows=0,
            accepted_rows=0,
            rejected_rows=0,
            excluded_rows=0,
            series_distribution={},
            issue_counts={code: 1},
            issues=(issue,),
            records=(),
            elapsed_seconds=round(perf_counter() - t0, 4),
            fatal_error=msg,
        )

    if expected_sha256 is not None and actual_sha != expected_sha256:
        return fatal("checksum_mismatch", f"SHA-256 mismatch: expected {expected_sha256}, got {actual_sha}")

    try:
        val = validate_archive(data, target_date, source_format)
    except csv.Error as exc:
        return fatal("malformed_csv", f"CSV parsing failed: {exc}")
    if not val.ok:
        return fatal(val.error_classification or "invalid_archive", val.message)

    with zipfile.ZipFile(io.BytesIO(data), "r") as zf:
        raw_csv = zf.read(zf.namelist()[0]).decode("utf-8-sig")

    reader = csv.DictReader(raw_csv.splitlines())
    series_counts: Counter[str] = Counter()
    issue_counts: Counter[str] = Counter()
    issues: list[NormalizationIssue] = []
    accepted_by_key: dict[tuple[date, str, str, str], NormalizedRecord] = {}
    conflicted_keys: set[tuple[date, str, str, str]] = set()
    first_seen_row: dict[tuple[date, str, str, str], NormalizedRecord] = {}
    source_rows = 0
    rejected_rows = 0
    excluded_rows = 0
    srs_key = "SERIES" if source_format is ArchiveFormat.LEGACY else "SctySrs"

    try:
        for row_number, row in enumerate(reader, start=2):
            source_rows += 1
            series_counts[(row.get(srs_key) or "").strip()] += 1
            rec, outcome, issue = _normalize_row(
                row, row_number, target_date, source_format, source_archive, actual_sha
            )
            if issue is not None:
                issue_counts[issue.code] += 1
                issues.append(issue)
            if outcome == "rejected":
                rejected_rows += 1
                continue
            if outcome == "excluded":
                excluded_rows += 1
                continue
            assert rec is not None
            key = (rec.date, rec.historical_symbol, rec.series, rec.isin)
            if key in conflicted_keys:
                rejected_rows += 1
                issue_counts["conflicting_duplicate"] += 1
                issues.append(
                    NormalizationIssue(
                        category=IssueCategory.ROW_ERROR,
                        code="conflicting_duplicate",
                        message=f"Row belongs to conflicting duplicate group {key}",
                        source_archive=source_archive,
                        source_row_number=row_number,
                        historical_symbol=rec.historical_symbol,
                        series=rec.series,
                        isin=rec.isin,
                    )
                )
                continue
            if key in accepted_by_key:
                prev = accepted_by_key[key]
                is_conflict = (
                    prev.open, prev.high, prev.low, prev.close, prev.volume, prev.previous_close
                ) != (
                    rec.open, rec.high, rec.low, rec.close, rec.volume, rec.previous_close
                )
                if is_conflict:
                    # Reject EVERY row in the conflicting group (no arbitrary first-row-wins).
                    del accepted_by_key[key]
                    conflicted_keys.add(key)
                    first_rec = first_seen_row[key]
                    rejected_rows += 2
                    issue_counts["conflicting_duplicate"] += 2
                    for conflict_rec in (first_rec, rec):
                        issues.append(
                            NormalizationIssue(
                                category=IssueCategory.ROW_ERROR,
                                code="conflicting_duplicate",
                                message=f"Conflicting duplicate key {key}",
                                source_archive=source_archive,
                                source_row_number=conflict_rec.source_row_number,
                                historical_symbol=conflict_rec.historical_symbol,
                                series=conflict_rec.series,
                                isin=conflict_rec.isin,
                            )
                        )
                else:
                    rejected_rows += 1
                    issue_counts["duplicate_record"] += 1
                    issues.append(
                        NormalizationIssue(
                            category=IssueCategory.ROW_ERROR,
                            code="duplicate_record",
                            message=f"Exact duplicate key {key}",
                            source_archive=source_archive,
                            source_row_number=row_number,
                            historical_symbol=rec.historical_symbol,
                            series=rec.series,
                            isin=rec.isin,
                        )
                    )
                continue
            accepted_by_key[key] = rec
            first_seen_row[key] = rec
    except csv.Error as exc:
        return fatal("malformed_csv", f"CSV parsing failed: {exc}")

    ordered_records = tuple(
        accepted_by_key[k] for k in sorted(accepted_by_key)
    )
    return ArchiveNormalizationResult(
        target_date=target_date,
        source_format=source_format.value,
        source_archive=source_archive,
        source_archive_sha256=actual_sha,
        source_rows=source_rows,
        accepted_rows=len(ordered_records),
        rejected_rows=rejected_rows,
        excluded_rows=excluded_rows,
        series_distribution=dict(sorted(series_counts.items())),
        issue_counts=dict(sorted(issue_counts.items())),
        issues=tuple(issues),
        records=ordered_records,
        elapsed_seconds=round(perf_counter() - t0, 4),
    )


def normalize_date_from_manifest(
    target_date: date,
    raw_dir: Path = DEFAULT_RAW_DIR,
    manifest: ManifestStore | None = None,
    calendar: TradingCalendar | None = None,
) -> ArchiveNormalizationResult:
    """Load, verify against manifest, and normalize one cached local archive."""
    if calendar is not None:
        calendar.classify(target_date)
    store = manifest or ManifestStore(Path(raw_dir) / "manifest.json")
    if manifest is None:
        store.load()
    key = target_date.isoformat()
    rec = store.records.get(key)
    if rec is None:
        msg = f"No manifest entry for {key}"
        return ArchiveNormalizationResult(
            target_date=target_date,
            source_format="unknown",
            source_archive="",
            source_archive_sha256="",
            source_rows=0,
            accepted_rows=0,
            rejected_rows=0,
            excluded_rows=0,
            series_distribution={},
            issue_counts={"missing_manifest_entry": 1},
            issues=(NormalizationIssue(IssueCategory.FATAL_ARCHIVE, "missing_manifest_entry", msg, ""),),
            records=(),
            elapsed_seconds=0.0,
            fatal_error=msg,
        )
    if rec.status not in _TRUSTED_MANIFEST_STATUSES:
        msg = f"Manifest entry for {key} has untrusted status {rec.status!r}"
        return ArchiveNormalizationResult(
            target_date=target_date,
            source_format=rec.source_format,
            source_archive=rec.archive_path,
            source_archive_sha256="",
            source_rows=0,
            accepted_rows=0,
            rejected_rows=0,
            excluded_rows=0,
            series_distribution={},
            issue_counts={"untrusted_manifest_status": 1},
            issues=(NormalizationIssue(IssueCategory.FATAL_ARCHIVE, "untrusted_manifest_status", msg, rec.archive_path),),
            records=(),
            elapsed_seconds=0.0,
            fatal_error=msg,
        )
    archive_path = Path(raw_dir) / rec.archive_path
    if not archive_path.is_file():
        msg = f"Missing archive file: {rec.archive_path}"
        return ArchiveNormalizationResult(
            target_date=target_date,
            source_format=rec.source_format,
            source_archive=rec.archive_path,
            source_archive_sha256="",
            source_rows=0,
            accepted_rows=0,
            rejected_rows=0,
            excluded_rows=0,
            series_distribution={},
            issue_counts={"missing_archive_file": 1},
            issues=(NormalizationIssue(IssueCategory.FATAL_ARCHIVE, "missing_archive_file", msg, rec.archive_path),),
            records=(),
            elapsed_seconds=0.0,
            fatal_error=msg,
        )
    data = archive_path.read_bytes()
    if rec.file_size is not None and len(data) != rec.file_size:
        msg = f"File size mismatch: expected {rec.file_size}, got {len(data)}"
        return ArchiveNormalizationResult(
            target_date=target_date,
            source_format=rec.source_format,
            source_archive=rec.archive_path,
            source_archive_sha256=hashlib.sha256(data).hexdigest(),
            source_rows=0,
            accepted_rows=0,
            rejected_rows=0,
            excluded_rows=0,
            series_distribution={},
            issue_counts={"file_size_mismatch": 1},
            issues=(NormalizationIssue(IssueCategory.FATAL_ARCHIVE, "file_size_mismatch", msg, rec.archive_path),),
            records=(),
            elapsed_seconds=0.0,
            fatal_error=msg,
        )
    return normalize_archive_bytes(
        data=data,
        target_date=target_date,
        source_format=ArchiveFormat(rec.source_format),
        source_archive=rec.archive_path,
        expected_sha256=rec.sha256,
    )


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    mode = parser.add_mutually_exclusive_group(required=True)
    mode.add_argument("--date", help="Single ISO date YYYY-MM-DD")
    mode.add_argument("--dates", nargs="+", help="Explicit ISO dates YYYY-MM-DD")
    mode.add_argument("--start", help="Inclusive range start YYYY-MM-DD (requires --end)")
    parser.add_argument("--end", help="Inclusive range end YYYY-MM-DD")
    parser.add_argument("--raw-dir", type=Path, default=DEFAULT_RAW_DIR)
    args = parser.parse_args(argv)

    try:
        cal = TradingCalendar.from_json()
        store = ManifestStore(args.raw_dir / "manifest.json")
        store.load()
        if args.date:
            targets = [_parse_iso_date(args.date)]
        elif args.dates:
            targets = [_parse_iso_date(s) for s in args.dates]
        else:
            if not args.end:
                parser.error("--start requires --end")
            targets = cal.expected_trading_sessions(_parse_iso_date(args.start), _parse_iso_date(args.end))
    except ValueError as exc:
        print(f"ERROR: {exc}", file=sys.stderr)
        return 2

    results = []
    all_ok = True
    for d in targets:
        res = normalize_date_from_manifest(d, raw_dir=args.raw_dir, manifest=store, calendar=cal)
        all_ok = all_ok and res.ok
        results.append({
            "date": res.target_date.isoformat(),
            "format": res.source_format,
            "ok": res.ok,
            "source_rows": res.source_rows,
            "accepted_rows": res.accepted_rows,
            "rejected_rows": res.rejected_rows,
            "excluded_rows": res.excluded_rows,
            "series_count": len(res.series_distribution),
            "issue_counts": res.issue_counts,
            "elapsed_seconds": res.elapsed_seconds,
            "fatal_error": res.fatal_error,
        })
    print(json.dumps({"results": results}, indent=2))
    return 0 if all_ok else 1


if __name__ == "__main__":
    raise SystemExit(main())
