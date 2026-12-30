"""Resumable, auditable NSE Capital Market BhavCopy acquisition engine.

Supports both legacy (before 2024-07-08) and UDiFF (from 2024-07-08) official
archive formats, atomic immutable storage under ``research/data/raw/bhavcopy/``,
strict ZIP/CSV/date validation, and an atomic JSON acquisition manifest.
"""

from __future__ import annotations

import argparse
from collections import Counter
from contextlib import contextmanager
import csv
from dataclasses import asdict, dataclass
from datetime import date, datetime, timezone
from email.utils import parsedate_to_datetime
from enum import Enum
import hashlib
import io
import json
import logging
import math
import os
from pathlib import Path, PurePosixPath
import random
import re
import sys
import time
from typing import Callable, Mapping
from urllib.parse import urljoin, urlparse
import zipfile
import zlib

import requests

from research.data_pipeline.trading_calendar import (
    BhavCopyStatus,
    SessionType,
    TradingCalendar,
)


logger = logging.getLogger(__name__)

UDIFF_TRANSITION_DATE = date(2024, 7, 8)
APPROVED_HOSTS = frozenset({"nsearchives.nseindia.com"})
MANIFEST_SCHEMA_VERSION = 1
DEFAULT_RAW_DIR = Path(__file__).resolve().parent.parent / "data" / "raw" / "bhavcopy"
DEFAULT_MIN_INTERVAL = 2.0
DEFAULT_CONNECT_TIMEOUT = 10.0
DEFAULT_READ_TIMEOUT = 30.0
DEFAULT_MAX_RETRIES = 3
DEFAULT_MAX_ACCESS_DENIALS = 2
MAX_REDIRECTS = 5
MAX_COMPRESSED_BYTES = 25 * 1024 * 1024
MAX_UNCOMPRESSED_BYTES = 100 * 1024 * 1024
MAX_COMPRESSION_RATIO = 50.0
MAX_RETRY_AFTER_SLEEP = 60.0

_MONTHS = (
    "", "JAN", "FEB", "MAR", "APR", "MAY", "JUN",
    "JUL", "AUG", "SEP", "OCT", "NOV", "DEC",
)
_MONTH_TO_NUM = {m: i for i, m in enumerate(_MONTHS) if m}
_LEGACY_DATE_RE = re.compile(r"^(\d{2})-([A-Z]{3})-(\d{4})$")

LEGACY_REQUIRED_COLUMNS = (
    "SYMBOL", "SERIES", "OPEN", "HIGH", "LOW", "CLOSE",
    "TOTTRDQTY", "TIMESTAMP", "ISIN",
)
UDIFF_REQUIRED_COLUMNS = (
    "TradDt", "TckrSymb", "SctySrs", "OpnPric", "HghPric",
    "LwPric", "ClsPric", "TtlTradgVol", "ISIN",
)
DEFAULT_HEADERS = {
    "User-Agent": (
        "Mozilla/5.0 (Windows NT 10.0; Win64; x64) "
        "AppleWebKit/537.36 (KHTML, like Gecko) Chrome/127.0.0.0 Safari/537.36"
    ),
    "Accept": "*/*",
    "Accept-Language": "en-US,en;q=0.9",
}
RETRYABLE_HTTP_STATUSES = frozenset({429, 500, 502, 503, 504})


class ArchiveFormat(str, Enum):
    LEGACY = "legacy"
    UDIFF = "udiff"


class AcquisitionStatus(str, Enum):
    DOWNLOADED = "downloaded"
    CACHE_HIT = "cache_hit"
    RECOVERED = "recovered"
    DRY_RUN = "dry_run"
    FAILED = "failed"
    DEFERRED = "deferred"
    CORRUPT_CACHE = "corrupt_cache"
    MISSING_ARCHIVE = "missing_archive"
    CONFLICT = "conflict"


@dataclass(frozen=True)
class SourceSpec:
    target_date: date
    source_format: ArchiveFormat
    filename: str
    url: str
    relative_path: str


@dataclass(frozen=True)
class ArchiveValidation:
    ok: bool
    error_classification: str | None = None
    message: str = "ok"
    row_count: int = 0
    member_name: str | None = None


@dataclass(frozen=True)
class ManifestRecord:
    requested_date: str
    calendar_classification: str
    source_format: str
    source_url: str
    status: str
    http_status: int | None
    attempts: int
    archive_path: str
    file_size: int | None
    sha256: str | None
    validation_result: str
    retrieved_at_utc: str
    error_classification: str | None
    retry_eligible: bool
    row_count: int = 0
    reconciliation_note: str | None = None


@dataclass(frozen=True)
class AcquisitionSummary:
    total: int
    counts: dict[str, int]
    reconciliation_findings: tuple[str, ...]
    records: tuple[ManifestRecord, ...]
    stopped_due_to_access_denial: bool = False

    @property
    def ok(self) -> bool:
        bad = {
            AcquisitionStatus.FAILED.value,
            AcquisitionStatus.DEFERRED.value,
            AcquisitionStatus.CORRUPT_CACHE.value,
            AcquisitionStatus.MISSING_ARCHIVE.value,
            AcquisitionStatus.CONFLICT.value,
        }
        return not any(self.counts.get(k, 0) for k in bad)


class ValidationError(ValueError):
    """Raised when an archive fails structural, schema, or date validation."""

    def __init__(self, error_classification: str, message: str) -> None:
        super().__init__(message)
        self.error_classification = error_classification


def _require_strict_date(value: object, label: str = "date") -> date:
    if type(value) is not date:
        raise ValueError(f"Expected datetime.date for {label}, got {value!r}")
    return value


def _parse_iso_date(text: str) -> date:
    if not isinstance(text, str) or len(text) != 10 or not text.isascii():
        raise ValueError(f"Invalid ISO date: {text!r}")
    return date.fromisoformat(text)


def _parse_legacy_date(text: str) -> date:
    m = _LEGACY_DATE_RE.match(text.strip().upper())
    if not m:
        raise ValueError(f"Invalid legacy TIMESTAMP: {text!r}")
    day_s, mon_s, year_s = m.groups()
    if mon_s not in _MONTH_TO_NUM:
        raise ValueError(f"Unknown legacy month abbreviation: {mon_s!r}")
    return date(int(year_s), _MONTH_TO_NUM[mon_s], int(day_s))


def resolve_source(target_date: date) -> SourceSpec:
    """Build deterministic HTTPS official NSE BhavCopy source metadata."""
    _require_strict_date(target_date, "target_date")
    if target_date < UDIFF_TRANSITION_DATE:
        fmt = ArchiveFormat.LEGACY
        mon = _MONTHS[target_date.month]
        filename = f"cm{target_date.day:02d}{mon}{target_date.year:04d}bhav.csv.zip"
        url = (
            f"https://nsearchives.nseindia.com/content/historical/EQUITIES/"
            f"{target_date.year:04d}/{mon}/{filename}"
        )
    else:
        fmt = ArchiveFormat.UDIFF
        filename = f"BhavCopy_NSE_CM_0_0_0_{target_date.year:04d}{target_date.month:02d}{target_date.day:02d}_F_0000.csv.zip"
        url = f"https://nsearchives.nseindia.com/content/cm/{filename}"
    rel = f"{fmt.value}/{target_date.year:04d}/{target_date.month:02d}/{filename}"
    _validate_url(url)
    return SourceSpec(
        target_date=target_date,
        source_format=fmt,
        filename=filename,
        url=url,
        relative_path=rel,
    )


def _validate_url(url: str) -> None:
    parsed = urlparse(url)
    if parsed.scheme != "https":
        raise ValidationError("invalid_redirect", f"Only HTTPS URLs are permitted: {url!r}")
    if parsed.username is not None or parsed.password is not None:
        raise ValidationError("invalid_redirect", f"Embedded credentials forbidden in URL: {url!r}")
    try:
        port = parsed.port
    except ValueError as exc:
        raise ValidationError("invalid_redirect", f"Invalid port in URL: {url!r}") from exc
    if port not in (None, 443):
        raise ValidationError("invalid_redirect", f"Unexpected port {port!r} in URL: {url!r}")
    if parsed.hostname not in APPROVED_HOSTS:
        raise ValidationError("invalid_redirect", f"Unapproved host {parsed.hostname!r} in URL: {url!r}")


def _is_safe_relative_archive_path(path_str: str) -> bool:
    if not path_str or "\\" in path_str or "\x00" in path_str:
        return False
    if path_str.startswith("/") or re.match(r"^[A-Za-z]:", path_str):
        return False
    parts = PurePosixPath(path_str).parts
    return bool(parts) and all(part not in ("", "..") for part in parts)


def _is_safe_member_name(name: str) -> bool:
    if not name or "\\" in name or "\x00" in name:
        return False
    if name.startswith("/") or re.match(r"^[A-Za-z]:", name):
        return False
    parts = PurePosixPath(name).parts
    if any(part in ("", "..") for part in parts):
        return False
    return len(parts) == 1 and name.lower().endswith(".csv")


def validate_archive(
    data: bytes,
    target_date: date,
    source_format: ArchiveFormat,
    max_compressed_bytes: int = MAX_COMPRESSED_BYTES,
    max_uncompressed_bytes: int = MAX_UNCOMPRESSED_BYTES,
    max_compression_ratio: float = MAX_COMPRESSION_RATIO,
) -> ArchiveValidation:
    """Validate ZIP structure, security constraints, CSV schema, and date."""
    if not data:
        return ArchiveValidation(False, "empty_archive", "Downloaded payload is empty")
    if len(data) > max_compressed_bytes:
        return ArchiveValidation(
            False, "size_limit_exceeded", f"Compressed size {len(data)} exceeds limit"
        )
    stripped = data.lstrip()[:64].lower()
    if stripped.startswith((b"<!doctype", b"<html", b"{", b"[")):
        return ArchiveValidation(
            False, "invalid_body", "HTML or JSON error response received instead of ZIP"
        )
    if data[:4] != b"PK\x03\x04":
        return ArchiveValidation(False, "invalid_zip", "Missing ZIP local file signature")
    try:
        with zipfile.ZipFile(io.BytesIO(data), "r") as zf:
            infos = zf.infolist()
            if not infos:
                return ArchiveValidation(False, "empty_archive", "ZIP archive contains no members")
            if len(infos) != 1:
                return ArchiveValidation(
                    False, "unexpected_members", f"Expected 1 CSV member, found {len(infos)}"
                )
            info = infos[0]
            if not _is_safe_member_name(info.filename):
                return ArchiveValidation(
                    False, "unsafe_member", f"Unsafe or unexpected archive member {info.filename!r}"
                )
            if info.flag_bits & 0x1:
                return ArchiveValidation(False, "encrypted_archive", "Encrypted ZIP member rejected")
            if info.file_size <= 0:
                return ArchiveValidation(False, "empty_archive", "CSV member is empty")
            if info.file_size > max_uncompressed_bytes:
                return ArchiveValidation(
                    False, "size_limit_exceeded", f"Uncompressed size {info.file_size} exceeds limit"
                )
            ratio = info.file_size / max(len(data), 1)
            if ratio > max_compression_ratio:
                return ArchiveValidation(
                    False, "compression_ratio_exceeded", f"Compression ratio {ratio:.1f} exceeds limit"
                )
            bad = zf.testzip()
            if bad is not None:
                return ArchiveValidation(False, "corrupt_zip", f"CRC failure on member {bad!r}")
            raw_bytes = zf.read(info.filename)
            if len(raw_bytes) > max_uncompressed_bytes:
                return ArchiveValidation(
                    False, "size_limit_exceeded", "Decoded CSV exceeds uncompressed limit"
                )
    except (zipfile.BadZipFile, zipfile.LargeZipFile, RuntimeError, EOFError, zlib.error) as exc:
        return ArchiveValidation(False, "corrupt_zip", f"ZIP validation failed: {exc}")

    try:
        text = raw_bytes.decode("utf-8-sig")
    except UnicodeDecodeError as exc:
        return ArchiveValidation(False, "encoding_error", f"CSV UTF-8 decode failed: {exc}")

    lines = text.splitlines()
    if not lines:
        return ArchiveValidation(False, "empty_csv", "CSV contains no lines")
    reader = csv.DictReader(lines)
    try:
        raw_fields = list(reader.fieldnames or [])
    except csv.Error as exc:
        return ArchiveValidation(False, "malformed_csv", f"CSV header parsing failed: {exc}")
    # Legacy NSE CSVs carry a trailing comma producing a trailing empty header "".
    stripped_nonempty = [f.strip() for f in raw_fields if f and f.strip()]
    if len(stripped_nonempty) != len(set(stripped_nonempty)):
        return ArchiveValidation(False, "schema_error", "Duplicate column names in CSV header")
    normalized_fields = set(stripped_nonempty)
    required = (
        LEGACY_REQUIRED_COLUMNS
        if source_format is ArchiveFormat.LEGACY
        else UDIFF_REQUIRED_COLUMNS
    )
    missing = [col for col in required if col not in normalized_fields]
    if missing:
        return ArchiveValidation(
            False, "schema_error", f"Missing required {source_format.value} columns: {missing}"
        )

    date_col = "TIMESTAMP" if source_format is ArchiveFormat.LEGACY else "TradDt"
    row_count = 0
    try:
        for row in reader:
            raw_dt = (row.get(date_col) or "").strip()
            if not raw_dt:
                return ArchiveValidation(False, "date_mismatch", f"Blank {date_col} value in CSV")
            parsed_dt = (
                _parse_legacy_date(raw_dt)
                if source_format is ArchiveFormat.LEGACY
                else _parse_iso_date(raw_dt)
            )
            if parsed_dt != target_date:
                return ArchiveValidation(
                    False,
                    "date_mismatch",
                    f"CSV {date_col}={parsed_dt} does not match requested date {target_date}",
                )
            row_count += 1
    except csv.Error as exc:
        return ArchiveValidation(False, "malformed_csv", f"CSV parsing failed: {exc}")
    except ValueError as exc:
        return ArchiveValidation(False, "date_mismatch", f"Invalid {date_col} value: {exc}")

    if row_count == 0:
        return ArchiveValidation(False, "empty_csv", "CSV contains header only and no data rows")
    return ArchiveValidation(True, None, "ok", row_count=row_count, member_name=info.filename)


def _sha256_bytes(data: bytes) -> str:
    return hashlib.sha256(data).hexdigest()


class ConcurrentAcquisitionError(RuntimeError):
    """Raised when another writer already holds the raw storage lock."""


@contextmanager
def _writer_lock(raw_dir: Path):
    """Enforce single-writer access via a non-blocking OS-managed file lock.

    Uses ``msvcrt.locking(LK_NBLCK)`` on Windows and ``fcntl.flock(LOCK_EX |
    LOCK_NB)`` on POSIX. The OS kernel automatically releases the lock on clean
    exit, unhandled exceptions, ``os._exit()``, and ``SIGKILL``, eliminating
    stale-lock files and PID-reuse races. The lock file itself is intentionally
    not unlinked on release to avoid inode/path replacement races.

    Limitations: local filesystem process exclusion only; does not provide
    distributed locking or power-loss durability.
    """
    raw_dir.mkdir(parents=True, exist_ok=True)
    lock_path = raw_dir / ".writer.lock"
    handle = lock_path.open("a+b")
    locked = False
    try:
        handle.seek(0)
        if os.name == "nt":
            import msvcrt

            try:
                msvcrt.locking(handle.fileno(), msvcrt.LK_NBLCK, 1)
            except OSError as exc:
                raise ConcurrentAcquisitionError(
                    f"Concurrent acquisition already holds OS lock {lock_path}"
                ) from exc
        else:  # pragma: no cover - POSIX path tested in Linux CI
            import fcntl

            try:
                fcntl.flock(handle.fileno(), fcntl.LOCK_EX | fcntl.LOCK_NB)
            except BlockingIOError as exc:
                raise ConcurrentAcquisitionError(
                    f"Concurrent acquisition already holds OS lock {lock_path}"
                ) from exc
        locked = True
        handle.seek(0)
        handle.truncate()
        handle.write(f"pid={os.getpid()}\n".encode("utf-8"))
        handle.flush()
        yield lock_path
    finally:
        if locked:
            try:
                handle.seek(0)
                if os.name == "nt":
                    import msvcrt

                    msvcrt.locking(handle.fileno(), msvcrt.LK_UNLCK, 1)
                else:  # pragma: no cover - POSIX path tested in Linux CI
                    import fcntl

                    fcntl.flock(handle.fileno(), fcntl.LOCK_UN)
            except OSError:
                pass
        handle.close()


def _atomic_write_bytes(dest: Path, data: bytes) -> None:
    dest.parent.mkdir(parents=True, exist_ok=True)
    tmp = dest.with_name(f".{dest.name}.{os.getpid()}.part")
    try:
        with tmp.open("wb") as handle:
            handle.write(data)
            handle.flush()
            os.fsync(handle.fileno())
        os.replace(tmp, dest)
    except Exception:
        if tmp.exists():
            tmp.unlink(missing_ok=True)
        raise


def _classify_request_exception(exc: Exception) -> tuple[str, bool]:
    msg = str(exc).lower()
    if isinstance(exc, requests.exceptions.SSLError):
        return "tls_error", False
    if isinstance(exc, requests.exceptions.ReadTimeout):
        return "read_timeout", True
    if isinstance(exc, requests.exceptions.ConnectTimeout):
        return "connect_timeout", True
    if isinstance(exc, requests.exceptions.ChunkedEncodingError):
        return "interrupted_download", True
    if isinstance(exc, requests.exceptions.ConnectionError):
        if any(tok in msg for tok in ("name or service not known", "getaddrinfo", "nodename", "dns")):
            return "dns_error", True
        return "connection_error", True
    return "network_error", True


def _reject_duplicate_json_keys(pairs: list[tuple[str, object]]) -> dict[str, object]:
    result: dict[str, object] = {}
    for key, value in pairs:
        if key in result:
            raise ValueError(f"Duplicate JSON key in manifest: {key!r}")
        result[key] = value
    return result


def _parse_retry_after(header_val: str | None, now_utc: datetime | None = None) -> float | None:
    if not header_val:
        return None
    text = header_val.strip()
    if text.isdigit():
        return float(text)
    if text.startswith("-"):
        return None
    try:
        dt = parsedate_to_datetime(text)
        if dt.tzinfo is None:
            dt = dt.replace(tzinfo=timezone.utc)
        ref = now_utc if now_utc is not None else datetime.now(timezone.utc)
        delta = (dt - ref).total_seconds()
        return max(0.0, delta)
    except (TypeError, ValueError, OverflowError):
        return None


class ManifestStore:
    """Atomic JSON manifest tracking acquisition state per requested date."""

    def __init__(self, path: Path) -> None:
        self.path = path
        self.records: dict[str, ManifestRecord] = {}

    def load(self) -> None:
        if not self.path.exists():
            self.records = {}
            return
        payload = json.loads(
            self.path.read_text(encoding="utf-8"),
            object_pairs_hook=_reject_duplicate_json_keys,
        )
        if not isinstance(payload, dict) or payload.get("schema_version") != MANIFEST_SCHEMA_VERSION:
            raise ValueError(f"Unsupported or corrupt manifest: {self.path}")
        raw_records = payload.get("records", {})
        if not isinstance(raw_records, dict):
            raise ValueError(f"Manifest 'records' must be an object: {self.path}")
        loaded: dict[str, ManifestRecord] = {}
        for k, v in raw_records.items():
            if not isinstance(v, dict):
                raise ValueError(f"Manifest record {k!r} must be an object")
            rec = ManifestRecord(**v)
            if not _is_safe_relative_archive_path(rec.archive_path):
                raise ValueError(f"Unsafe archive_path in manifest for {k!r}: {rec.archive_path!r}")
            loaded[k] = rec
        self.records = loaded

    def save(self) -> None:
        payload = {
            "schema_version": MANIFEST_SCHEMA_VERSION,
            "updated_at_utc": datetime.now(timezone.utc).isoformat(),
            "records": {k: asdict(self.records[k]) for k in sorted(self.records)},
        }
        data = (json.dumps(payload, indent=2, sort_keys=False) + "\n").encode("utf-8")
        _atomic_write_bytes(self.path, data)


class BhavCopyAcquirer:
    """Deterministic, resumable downloader for historical NSE BhavCopy ZIPs."""

    def __init__(
        self,
        calendar: TradingCalendar,
        raw_dir: Path = DEFAULT_RAW_DIR,
        session: requests.Session | None = None,
        min_interval: float = DEFAULT_MIN_INTERVAL,
        connect_timeout: float = DEFAULT_CONNECT_TIMEOUT,
        read_timeout: float = DEFAULT_READ_TIMEOUT,
        max_retries: int = DEFAULT_MAX_RETRIES,
        max_access_denials: int = DEFAULT_MAX_ACCESS_DENIALS,
        clock: Callable[[], float] = time.monotonic,
        sleep: Callable[[float], None] = time.sleep,
        jitter: Callable[[], float] = random.random,
        now_utc: Callable[[], datetime] = lambda: datetime.now(timezone.utc),
    ) -> None:
        if (
            not math.isfinite(min_interval) or min_interval < 0
            or not math.isfinite(connect_timeout) or connect_timeout <= 0
            or not math.isfinite(read_timeout) or read_timeout <= 0
            or type(max_retries) is not int or max_retries < 0
            or type(max_access_denials) is not int or max_access_denials < 1
        ):
            raise ValueError("Invalid timing or retry configuration")
        self.calendar = calendar
        self.raw_dir = Path(raw_dir)
        self.session = session or requests.Session()
        self.min_interval = min_interval
        self.connect_timeout = connect_timeout
        self.read_timeout = read_timeout
        self.max_retries = max_retries
        self.max_access_denials = max_access_denials
        self.clock = clock
        self.sleep = sleep
        self.jitter = jitter
        self.now_utc = now_utc
        self._last_request_ts: float | None = None
        self.manifest = ManifestStore(self.raw_dir / "manifest.json")
        self.manifest.load()

    def _pace(self) -> None:
        if self._last_request_ts is not None and self.min_interval > 0:
            elapsed = self.clock() - self._last_request_ts
            wait = self.min_interval - elapsed
            if wait > 0:
                self.sleep(wait)
        self._last_request_ts = self.clock()

    def _http_get_safe(self, url: str) -> tuple[int, bytes, dict[str, str]]:
        current_url = url
        for _ in range(MAX_REDIRECTS + 1):
            _validate_url(current_url)
            self._pace()
            resp = self.session.get(
                current_url,
                headers=DEFAULT_HEADERS,
                timeout=(self.connect_timeout, self.read_timeout),
                stream=True,
                allow_redirects=False,
            )
            try:
                status = resp.status_code
                hdrs = {k.lower(): v for k, v in resp.headers.items()}
                if status in (301, 302, 303, 307, 308):
                    location = hdrs.get("location")
                    if not location:
                        raise ValidationError("invalid_redirect", "Redirect missing Location header")
                    next_url = urljoin(current_url, location)
                    _validate_url(next_url)
                    current_url = next_url
                    continue
                if status != 200:
                    return status, b"", hdrs
                chunks: list[bytes] = []
                total = 0
                for chunk in resp.iter_content(chunk_size=65536):
                    if not chunk:
                        continue
                    total += len(chunk)
                    if total > MAX_COMPRESSED_BYTES:
                        raise ValidationError(
                            "size_limit_exceeded", f"Stream exceeded {MAX_COMPRESSED_BYTES} bytes"
                        )
                    chunks.append(chunk)
                body = b"".join(chunks)
                cl_raw = hdrs.get("content-length")
                if cl_raw is not None:
                    cl_text = cl_raw.strip()
                    if not cl_text.isdigit() or int(cl_text) != len(body):
                        raise requests.exceptions.ChunkedEncodingError(
                            f"Content-Length mismatch: header={cl_raw!r}, received={len(body)}"
                        )
                return status, body, hdrs
            finally:
                resp.close()
        raise ValidationError("invalid_redirect", "Exceeded maximum redirect hops")

    def _check_existing(self, spec: SourceSpec, cls_type: SessionType) -> ManifestRecord | None:
        dest = self.raw_dir / spec.relative_path
        existing = self.manifest.records.get(spec.target_date.isoformat())
        now_iso = self.now_utc().isoformat()
        if dest.exists():
            data = dest.read_bytes()
            sha = _sha256_bytes(data)
            val = validate_archive(data, spec.target_date, spec.source_format)
            if not val.ok:
                return ManifestRecord(
                    requested_date=spec.target_date.isoformat(),
                    calendar_classification=cls_type.value,
                    source_format=spec.source_format.value,
                    source_url=spec.url,
                    status=AcquisitionStatus.CORRUPT_CACHE.value,
                    http_status=None,
                    attempts=existing.attempts if existing else 0,
                    archive_path=spec.relative_path,
                    file_size=len(data),
                    sha256=sha,
                    validation_result=val.message,
                    retrieved_at_utc=now_iso,
                    error_classification=val.error_classification,
                    retry_eligible=False,
                )
            if existing and existing.sha256 and existing.sha256 != sha:
                return ManifestRecord(
                    requested_date=spec.target_date.isoformat(),
                    calendar_classification=cls_type.value,
                    source_format=spec.source_format.value,
                    source_url=spec.url,
                    status=AcquisitionStatus.CONFLICT.value,
                    http_status=existing.http_status,
                    attempts=existing.attempts,
                    archive_path=spec.relative_path,
                    file_size=len(data),
                    sha256=sha,
                    validation_result="cached SHA-256 differs from manifest",
                    retrieved_at_utc=now_iso,
                    error_classification="checksum_conflict",
                    retry_eligible=False,
                )
            status = (
                AcquisitionStatus.CACHE_HIT.value
                if existing and existing.status in (
                    AcquisitionStatus.DOWNLOADED.value,
                    AcquisitionStatus.CACHE_HIT.value,
                    AcquisitionStatus.RECOVERED.value,
                )
                else AcquisitionStatus.RECOVERED.value
            )
            return ManifestRecord(
                requested_date=spec.target_date.isoformat(),
                calendar_classification=cls_type.value,
                source_format=spec.source_format.value,
                source_url=spec.url,
                status=status,
                http_status=existing.http_status if existing else None,
                attempts=existing.attempts if existing else 0,
                archive_path=spec.relative_path,
                file_size=len(data),
                sha256=sha,
                validation_result="ok",
                retrieved_at_utc=existing.retrieved_at_utc if existing else now_iso,
                error_classification=None,
                retry_eligible=False,
                row_count=val.row_count,
                reconciliation_note=(
                    "unexpected_archive_on_non_trading_date"
                    if cls_type.is_non_trading
                    else ("archive_on_unresolved_date" if cls_type is SessionType.UNKNOWN else None)
                ),
            )
        if existing and existing.status in (
            AcquisitionStatus.DOWNLOADED.value,
            AcquisitionStatus.CACHE_HIT.value,
            AcquisitionStatus.RECOVERED.value,
        ):
            return ManifestRecord(
                requested_date=spec.target_date.isoformat(),
                calendar_classification=cls_type.value,
                source_format=spec.source_format.value,
                source_url=spec.url,
                status=AcquisitionStatus.MISSING_ARCHIVE.value,
                http_status=existing.http_status,
                attempts=existing.attempts,
                archive_path=spec.relative_path,
                file_size=existing.file_size,
                sha256=existing.sha256,
                validation_result="manifest references missing archive",
                retrieved_at_utc=now_iso,
                error_classification="missing_archive",
                retry_eligible=True,
            )
        return None

    def acquire_dates(
        self,
        dates: list[date],
        dry_run: bool = False,
        verify_cache_only: bool = False,
        resume: bool = True,
    ) -> AcquisitionSummary:
        if dry_run or verify_cache_only:
            return self._acquire_dates_unlocked(
                dates, dry_run=dry_run, verify_cache_only=verify_cache_only, resume=resume
            )
        with _writer_lock(self.raw_dir):
            self.manifest.load()
            return self._acquire_dates_unlocked(
                dates, dry_run=False, verify_cache_only=False, resume=resume
            )

    def _acquire_dates_unlocked(
        self,
        dates: list[date],
        dry_run: bool = False,
        verify_cache_only: bool = False,
        resume: bool = True,
    ) -> AcquisitionSummary:
        records: list[ManifestRecord] = []
        findings: list[str] = []
        counts: dict[str, int] = {}
        consecutive_denials = 0
        stopped_denied = False

        for d in dates:
            _require_strict_date(d, "target_date")
            day = self.calendar.classify(d)
            spec = resolve_source(d)
            if dry_run:
                rec = ManifestRecord(
                    requested_date=d.isoformat(),
                    calendar_classification=day.classification.value,
                    source_format=spec.source_format.value,
                    source_url=spec.url,
                    status=AcquisitionStatus.DRY_RUN.value,
                    http_status=None,
                    attempts=0,
                    archive_path=spec.relative_path,
                    file_size=None,
                    sha256=None,
                    validation_result="dry_run",
                    retrieved_at_utc=self.now_utc().isoformat(),
                    error_classification=None,
                    retry_eligible=False,
                )
                records.append(rec)
                counts[rec.status] = counts.get(rec.status, 0) + 1
                continue

            if resume or verify_cache_only:
                cached = self._check_existing(spec, day.classification)
                if cached is not None:
                    if cached.status == AcquisitionStatus.MISSING_ARCHIVE.value and not verify_cache_only:
                        # Manifest referenced a missing file; fall through to re-acquire cleanly.
                        self.manifest.records[d.isoformat()] = cached
                        self.manifest.save()
                    else:
                        if self.manifest.records.get(d.isoformat()) != cached:
                            self.manifest.records[d.isoformat()] = cached
                            self.manifest.save()
                        records.append(cached)
                        counts[cached.status] = counts.get(cached.status, 0) + 1
                        if cached.reconciliation_note:
                            findings.append(f"{d}: {cached.reconciliation_note}")
                        continue

            if verify_cache_only:
                rec = ManifestRecord(
                    requested_date=d.isoformat(),
                    calendar_classification=day.classification.value,
                    source_format=spec.source_format.value,
                    source_url=spec.url,
                    status=AcquisitionStatus.MISSING_ARCHIVE.value,
                    http_status=None,
                    attempts=0,
                    archive_path=spec.relative_path,
                    file_size=None,
                    sha256=None,
                    validation_result="not cached",
                    retrieved_at_utc=self.now_utc().isoformat(),
                    error_classification="missing_archive",
                    retry_eligible=True,
                )
                records.append(rec)
                counts[rec.status] = counts.get(rec.status, 0) + 1
                continue

            if stopped_denied:
                rec = ManifestRecord(
                    requested_date=d.isoformat(),
                    calendar_classification=day.classification.value,
                    source_format=spec.source_format.value,
                    source_url=spec.url,
                    status=AcquisitionStatus.DEFERRED.value,
                    http_status=None,
                    attempts=0,
                    archive_path=spec.relative_path,
                    file_size=None,
                    sha256=None,
                    validation_result="deferred after repeated access denial",
                    retrieved_at_utc=self.now_utc().isoformat(),
                    error_classification="access_denied_defer",
                    retry_eligible=True,
                )
                self.manifest.records[d.isoformat()] = rec
                self.manifest.save()
                records.append(rec)
                counts[rec.status] = counts.get(rec.status, 0) + 1
                continue

            rec = self._fetch_with_retries(spec, day.classification)
            if rec.error_classification == "http_403":
                consecutive_denials += 1
                if consecutive_denials >= self.max_access_denials:
                    stopped_denied = True
            elif rec.status == AcquisitionStatus.DOWNLOADED.value:
                consecutive_denials = 0
            self.manifest.records[d.isoformat()] = rec
            self.manifest.save()
            records.append(rec)
            counts[rec.status] = counts.get(rec.status, 0) + 1
            if rec.reconciliation_note:
                findings.append(f"{d}: {rec.reconciliation_note}")

        return AcquisitionSummary(
            total=len(records),
            counts=counts,
            reconciliation_findings=tuple(findings),
            records=tuple(records),
            stopped_due_to_access_denial=stopped_denied,
        )

    def _fetch_with_retries(self, spec: SourceSpec, cls_type: SessionType) -> ManifestRecord:
        last_status: int | None = None
        last_err = "unknown_error"
        last_msg = "acquisition failed"
        retry_eligible = False

        for attempt in range(1, self.max_retries + 2):
            try:
                http_status, data, hdrs = self._http_get_safe(spec.url)
                last_status = http_status
                if http_status == 200:
                    val = validate_archive(data, spec.target_date, spec.source_format)
                    if not val.ok:
                        last_err = val.error_classification or "invalid_archive"
                        last_msg = val.message
                        retry_eligible = False
                        break
                    dest = self.raw_dir / spec.relative_path
                    _atomic_write_bytes(dest, data)
                    sha = _sha256_bytes(data)
                    note = None
                    if cls_type.is_non_trading:
                        note = "unexpected_archive_on_non_trading_date"
                    elif cls_type is SessionType.UNKNOWN:
                        note = "archive_on_unresolved_date"
                    return ManifestRecord(
                        requested_date=spec.target_date.isoformat(),
                        calendar_classification=cls_type.value,
                        source_format=spec.source_format.value,
                        source_url=spec.url,
                        status=AcquisitionStatus.DOWNLOADED.value,
                        http_status=200,
                        attempts=attempt,
                        archive_path=spec.relative_path,
                        file_size=len(data),
                        sha256=sha,
                        validation_result="ok",
                        retrieved_at_utc=self.now_utc().isoformat(),
                        error_classification=None,
                        retry_eligible=False,
                        row_count=val.row_count,
                        reconciliation_note=note,
                    )
                if http_status == 403:
                    last_err, last_msg, retry_eligible = "http_403", "Access denied (HTTP 403)", True
                    break
                if http_status == 404:
                    last_err, last_msg, retry_eligible = (
                        "http_404",
                        "Archive not found (HTTP 404); not proof of market closure",
                        False,
                    )
                    break
                if http_status in RETRYABLE_HTTP_STATUSES:
                    last_err = f"http_{http_status}"
                    last_msg = f"Retryable HTTP {http_status}"
                    retry_eligible = True
                    if attempt <= self.max_retries:
                        ra = _parse_retry_after(hdrs.get("retry-after"), now_utc=self.now_utc())
                        if ra is not None and ra > MAX_RETRY_AFTER_SLEEP:
                            last_err = f"retry_after_deferred_{http_status}"
                            last_msg = f"Server requested Retry-After {ra:.1f}s > limit {MAX_RETRY_AFTER_SLEEP:.1f}s"
                            retry_eligible = True
                            break
                        backoff = ra if ra is not None else (2 ** (attempt - 1)) + self.jitter()
                        self.sleep(backoff)
                        continue
                    break
                last_err = f"http_{http_status}"
                last_msg = f"Unexpected HTTP {http_status}"
                retry_eligible = False
                break
            except ValidationError as exc:
                last_err, last_msg, retry_eligible = exc.error_classification, str(exc), False
                break
            except requests.RequestException as exc:
                err_cls, can_retry = _classify_request_exception(exc)
                last_err, last_msg, retry_eligible = err_cls, str(exc), can_retry
                if can_retry and attempt <= self.max_retries:
                    self.sleep((2 ** (attempt - 1)) + self.jitter())
                    continue
                break

        return ManifestRecord(
            requested_date=spec.target_date.isoformat(),
            calendar_classification=cls_type.value,
            source_format=spec.source_format.value,
            source_url=spec.url,
            status=AcquisitionStatus.FAILED.value,
            http_status=last_status,
            attempts=attempt,
            archive_path=spec.relative_path,
            file_size=None,
            sha256=None,
            validation_result=last_msg,
            retrieved_at_utc=self.now_utc().isoformat(),
            error_classification=last_err,
            retry_eligible=retry_eligible,
        )

    def acquire_range(
        self,
        start: date,
        end: date,
        dry_run: bool = False,
        verify_cache_only: bool = False,
        resume: bool = True,
    ) -> AcquisitionSummary:
        sessions = self.calendar.expected_trading_sessions(start, end)
        return self.acquire_dates(
            sessions, dry_run=dry_run, verify_cache_only=verify_cache_only, resume=resume
        )


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    mode = parser.add_mutually_exclusive_group(required=True)
    mode.add_argument("--date", help="Single ISO date YYYY-MM-DD")
    mode.add_argument("--start", help="Inclusive range start YYYY-MM-DD (requires --end)")
    mode.add_argument("--reconcile-dates", nargs="+", help="Explicit dates to probe/reconcile")
    parser.add_argument("--end", help="Inclusive range end YYYY-MM-DD")
    parser.add_argument("--raw-dir", type=Path, default=DEFAULT_RAW_DIR)
    parser.add_argument("--dry-run", action="store_true")
    parser.add_argument("--verify-cache", action="store_true")
    parser.add_argument("--no-resume", action="store_true")
    parser.add_argument("--max-retries", type=int, default=DEFAULT_MAX_RETRIES)
    parser.add_argument("--min-interval", type=float, default=DEFAULT_MIN_INTERVAL)
    parser.add_argument("--timeout-connect", type=float, default=DEFAULT_CONNECT_TIMEOUT)
    parser.add_argument("--timeout-read", type=float, default=DEFAULT_READ_TIMEOUT)
    args = parser.parse_args(argv)

    logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(message)s")
    try:
        cal = TradingCalendar.from_json()
        acquirer = BhavCopyAcquirer(
            calendar=cal,
            raw_dir=args.raw_dir,
            min_interval=args.min_interval,
            connect_timeout=args.timeout_connect,
            read_timeout=args.timeout_read,
            max_retries=args.max_retries,
        )
        if args.date:
            d = _parse_iso_date(args.date)
            cal.classify(d)
            summary = acquirer.acquire_dates(
                [d], dry_run=args.dry_run, verify_cache_only=args.verify_cache, resume=not args.no_resume
            )
        elif args.reconcile_dates:
            ds = [_parse_iso_date(s) for s in args.reconcile_dates]
            for d in ds:
                cal.classify(d)
            summary = acquirer.acquire_dates(
                ds, dry_run=args.dry_run, verify_cache_only=args.verify_cache, resume=not args.no_resume
            )
        else:
            if not args.end:
                parser.error("--start requires --end")
            summary = acquirer.acquire_range(
                _parse_iso_date(args.start),
                _parse_iso_date(args.end),
                dry_run=args.dry_run,
                verify_cache_only=args.verify_cache,
                resume=not args.no_resume,
            )
    except ValueError as exc:
        print(f"ERROR: {exc}", file=sys.stderr)
        return 2

    print(json.dumps({
        "total": summary.total,
        "counts": summary.counts,
        "stopped_due_to_access_denial": summary.stopped_due_to_access_denial,
        "reconciliation_findings": list(summary.reconciliation_findings),
        "records": [asdict(r) for r in summary.records],
    }, indent=2))
    return 0 if summary.ok else 1


if __name__ == "__main__":
    raise SystemExit(main())
