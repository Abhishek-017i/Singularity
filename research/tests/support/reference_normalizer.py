"""Independent test-only reference normalizer for NSE BhavCopy archives.

Implements legacy (< 2024-07-08) and UDiFF (>= 2024-07-08) normalization rules
from scratch using only the Python standard library. Does NOT import any code
from ``research.data_pipeline``.
"""

from __future__ import annotations

from collections import Counter
import csv
from dataclasses import dataclass
from datetime import date
from decimal import Decimal
import hashlib
import io
import zipfile


_MONTHS = {
    "JAN": 1, "FEB": 2, "MAR": 3, "APR": 4, "MAY": 5, "JUN": 6,
    "JUL": 7, "AUG": 8, "SEP": 9, "OCT": 10, "NOV": 11, "DEC": 12,
}


@dataclass(frozen=True)
class RefRecord:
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
class RefResult:
    ok: bool
    source_rows: int
    accepted_rows: int
    rejected_rows: int
    excluded_rows: int
    records: tuple[RefRecord, ...]
    issue_counts: dict[str, int]


def _is_ascii_decimal(s: str) -> bool:
    if not s or len(s) > 40:
        return False
    parts = s.split(".")
    if len(parts) > 2:
        return False
    for p in parts:
        if not p:
            return False
        if not all("0" <= ch <= "9" for ch in p):
            return False
    return True


def _ref_decimal(raw: str | None, allow_blank: bool = False) -> tuple[bool, Decimal | None]:
    text = (raw or "").strip()
    if not text:
        return (True, None) if allow_blank else (False, None)
    if not _is_ascii_decimal(text):
        return (False, None)
    val = Decimal(text)
    if val > Decimal("1e15"):
        return (False, None)
    return (True, val)


def _ref_int(raw: str | None, allow_blank: bool = False) -> tuple[bool, int | None]:
    text = (raw or "").strip()
    if not text:
        return (True, None) if allow_blank else (False, None)
    if len(text) > 40 or not all("0" <= ch <= "9" for ch in text):
        return (False, None)
    val = int(text)
    if val > 10**15:
        return (False, None)
    return (True, val)


def _ref_isin_ok(s: str) -> bool:
    if len(s) != 12:
        return False
    if not all("A" <= ch <= "Z" for ch in s[:2]):
        return False
    if not all(("A" <= ch <= "Z") or ("0" <= ch <= "9") for ch in s[2:11]):
        return False
    return "0" <= s[11] <= "9"


def _ref_parse_date(text: str, fmt: str) -> date | None:
    if fmt == "legacy":
        parts = text.split("-")
        if len(parts) != 3 or len(parts[0]) != 2 or len(parts[1]) != 3 or len(parts[2]) != 4:
            return None
        if not (parts[0].isdigit() and parts[2].isdigit()):
            return None
        mon = _MONTHS.get(parts[1].upper())
        if mon is None:
            return None
        try:
            return date(int(parts[2]), mon, int(parts[0]))
        except ValueError:
            return None
    parts = text.split("-")
    if len(parts) != 3 or len(parts[0]) != 4 or len(parts[1]) != 2 or len(parts[2]) != 2:
        return None
    if not all(p.isascii() and p.isdigit() for p in parts):
        return None
    try:
        return date(int(parts[0]), int(parts[1]), int(parts[2]))
    except ValueError:
        return None


def ref_normalize_archive_bytes(
    data: bytes,
    target_date: date,
    source_format: str,
    source_archive: str,
) -> RefResult:
    sha = hashlib.sha256(data).hexdigest()
    try:
        with zipfile.ZipFile(io.BytesIO(data), "r") as zf:
            text = zf.read(zf.namelist()[0]).decode("utf-8-sig")
    except Exception:
        return RefResult(False, 0, 0, 0, 0, (), {"invalid_archive": 1})

    reader = csv.DictReader(text.splitlines())
    source_rows = 0
    rejected = 0
    excluded = 0
    issues: Counter[str] = Counter()
    accepted: dict[tuple[date, str, str, str], RefRecord] = {}
    conflicted: set[tuple[date, str, str, str]] = set()
    first_seen: dict[tuple[date, str, str, str], RefRecord] = {}

    try:
        for row_num, row in enumerate(reader, start=2):
            source_rows += 1
            if None in row or any(k is None for k in row):
                rejected += 1
                issues["malformed_row"] += 1
                continue
            if source_format == "legacy":
                raw_dt = (row.get("TIMESTAMP") or "").strip()
                sym = (row.get("SYMBOL") or "").strip()
                srs = (row.get("SERIES") or "").strip()
                isin = (row.get("ISIN") or "").strip()
                ro, rh, rl, rc = row.get("OPEN"), row.get("HIGH"), row.get("LOW"), row.get("CLOSE")
                rvol, rprev = row.get("TOTTRDQTY"), row.get("PREVCLOSE")
                rval, rtrd = row.get("TOTTRDVAL"), row.get("TOTALTRADES")
                iid, itp = None, None
            else:
                raw_dt = (row.get("TradDt") or "").strip()
                sym = (row.get("TckrSymb") or "").strip()
                srs = (row.get("SctySrs") or "").strip()
                isin = (row.get("ISIN") or "").strip()
                ro, rh, rl, rc = row.get("OpnPric"), row.get("HghPric"), row.get("LwPric"), row.get("ClsPric")
                rvol, rprev = row.get("TtlTradgVol"), row.get("PrvsClsgPric")
                rval, rtrd = row.get("TtlTrfVal"), row.get("TtlNbOfTxsExctd")
                iid = (row.get("FinInstrmId") or "").strip() or None
                itp = (row.get("FinInstrmTp") or "").strip() or None

            dt = _ref_parse_date(raw_dt, source_format)
            if dt is None:
                rejected += 1
                issues["invalid_date"] += 1
                continue
            if dt != target_date:
                rejected += 1
                issues["date_mismatch"] += 1
                continue
            if not sym:
                rejected += 1
                issues["missing_symbol"] += 1
                continue
            if not srs:
                rejected += 1
                issues["missing_series"] += 1
                continue
            if source_format == "udiff" and itp is not None and itp != "STK":
                excluded += 1
                issues["non_equity_instrument_type"] += 1
                continue
            if srs != "EQ":
                excluded += 1
                issues["non_eq_series"] += 1
                continue
            if not _ref_isin_ok(isin):
                rejected += 1
                issues["invalid_isin"] += 1
                continue

            ok_o, op = _ref_decimal(ro)
            ok_h, hi = _ref_decimal(rh)
            ok_l, lo = _ref_decimal(rl)
            ok_c, cl = _ref_decimal(rc)
            ok_p, pv = _ref_decimal(rprev, allow_blank=True)
            ok_v, vol = _ref_int(rvol)
            ok_tv, tv = _ref_decimal(rval, allow_blank=True)
            ok_tt, tt = _ref_int(rtrd, allow_blank=True)
            if not (ok_o and ok_h and ok_l and ok_c and ok_p and ok_v and ok_tv and ok_tt):
                rejected += 1
                issues["invalid_numeric"] += 1
                continue
            assert op is not None and hi is not None and lo is not None and cl is not None and vol is not None
            if hi < lo or hi < op or hi < cl or lo > op or lo > cl:
                rejected += 1
                issues["invalid_ohlc"] += 1
                continue
            if vol == 0:
                issues["zero_volume"] += 1
            elif op == 0 or hi == 0 or lo == 0 or cl == 0:
                issues["zero_price"] += 1

            rec = RefRecord(
                date=dt,
                historical_symbol=sym,
                series=srs,
                isin=isin,
                open=op,
                high=hi,
                low=lo,
                close=cl,
                volume=vol,
                previous_close=pv,
                source_format=source_format,
                source_archive=source_archive,
                source_archive_sha256=sha,
                source_row_number=row_num,
                instrument_id=iid,
                instrument_type=itp,
                traded_value=tv,
                total_trades=tt,
            )
            key = (dt, sym, srs, isin)
            if key in conflicted:
                rejected += 1
                issues["conflicting_duplicate"] += 1
                continue
            if key in accepted:
                prev = accepted[key]
                same = (
                    prev.open, prev.high, prev.low, prev.close, prev.volume, prev.previous_close
                ) == (
                    rec.open, rec.high, rec.low, rec.close, rec.volume, rec.previous_close
                )
                if not same:
                    del accepted[key]
                    conflicted.add(key)
                    rejected += 2
                    issues["conflicting_duplicate"] += 2
                else:
                    rejected += 1
                    issues["duplicate_record"] += 1
                continue
            accepted[key] = rec
            first_seen[key] = rec
    except csv.Error:
        return RefResult(False, 0, 0, 0, 0, (), {"malformed_csv": 1})

    ordered = tuple(accepted[k] for k in sorted(accepted))
    return RefResult(True, source_rows, len(ordered), rejected, excluded, ordered, dict(sorted(issues.items())))
