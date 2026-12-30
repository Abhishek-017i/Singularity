"""Deterministic Apache Parquet storage and atomic generation publication.

Provides:
- Explicit Arrow schemas for validated raw prices (``decimal128(18, 4)``,
  signed ``int64`` volume, nullable ``previous_close``), stock-session
  readiness cells (all 5 quality dimensions), and quality findings.
- Strict validation rejecting silent rounding, decimal/integer overflow,
  duplicate keys, invalid dates, and quarantined identities.
- Generation-based atomic dataset publication with an exclusive lock,
  immutable generation directories, SHA-256 manifest verification, and an
  atomic ``current.json`` pointer so readers never observe partial publishes.

Never stores raw observations as certified adjusted prices.
"""

from __future__ import annotations

from contextlib import contextmanager
from dataclasses import dataclass
from datetime import date
from decimal import Decimal, InvalidOperation
import hashlib
import json
import os
from pathlib import Path
import shutil
import tempfile
from typing import Callable, Iterator
import uuid

import pyarrow as pa
import pyarrow.parquet as pq


STORAGE_SCHEMA_VERSION = 1
_PRICE_SCALE = Decimal("0.0001")
_MAX_INT64 = (1 << 63) - 1
_QUARANTINED_TICKERS = frozenset({"AFFLE", "NAVA", "VBL"})

RAW_PRICES_ARROW_SCHEMA = pa.schema([
    pa.field("trading_date", pa.date32(), nullable=False),
    pa.field("security_id", pa.string(), nullable=False),
    pa.field("universe_ticker", pa.string(), nullable=False),
    pa.field("historical_symbol", pa.string(), nullable=False),
    pa.field("historical_isin", pa.string(), nullable=False),
    pa.field("series", pa.string(), nullable=False),
    pa.field("open", pa.decimal128(18, 4), nullable=False),
    pa.field("high", pa.decimal128(18, 4), nullable=False),
    pa.field("low", pa.decimal128(18, 4), nullable=False),
    pa.field("close", pa.decimal128(18, 4), nullable=False),
    pa.field("volume", pa.int64(), nullable=False),
    pa.field("previous_close", pa.decimal128(18, 4), nullable=True),
    pa.field("source_archive", pa.string(), nullable=False),
    pa.field("source_archive_sha256", pa.string(), nullable=False),
    pa.field("source_row_number", pa.int64(), nullable=False),
    pa.field("identity_policy", pa.string(), nullable=False),
    pa.field("identity_status", pa.string(), nullable=False),
    pa.field("quality_status", pa.string(), nullable=False),
    pa.field("corporate_action_coverage", pa.string(), nullable=False),
    pa.field("adjustment_eligibility", pa.string(), nullable=False),
    pa.field("research_readiness", pa.string(), nullable=False),
])

READINESS_ARROW_SCHEMA = pa.schema([
    pa.field("trading_date", pa.date32(), nullable=False),
    pa.field("security_id", pa.string(), nullable=False),
    pa.field("universe_ticker", pa.string(), nullable=False),
    pa.field("identity_policy", pa.string(), nullable=False),
    pa.field("cell_state", pa.string(), nullable=False),
    pa.field("raw_valid", pa.bool_(), nullable=False),
    pa.field("identity_status", pa.string(), nullable=False),
    pa.field("corporate_action_coverage", pa.string(), nullable=False),
    pa.field("adjustment_eligibility", pa.string(), nullable=False),
    pa.field("research_readiness", pa.string(), nullable=False),
    pa.field("historical_symbol", pa.string(), nullable=True),
    pa.field("historical_isin", pa.string(), nullable=True),
    pa.field("source_archive", pa.string(), nullable=True),
    pa.field("source_row_number", pa.int64(), nullable=True),
])

QUALITY_FINDING_ARROW_SCHEMA = pa.schema([
    pa.field("finding_id", pa.string(), nullable=False),
    pa.field("identity_policy", pa.string(), nullable=False),
    pa.field("code", pa.string(), nullable=False),
    pa.field("severity", pa.string(), nullable=False),
    pa.field("disposition", pa.string(), nullable=False),
    pa.field("security_id", pa.string(), nullable=True),
    pa.field("universe_ticker", pa.string(), nullable=True),
    pa.field("historical_symbol", pa.string(), nullable=True),
    pa.field("historical_isin", pa.string(), nullable=True),
    pa.field("trading_date", pa.date32(), nullable=False),
    pa.field("field", pa.string(), nullable=False),
    pa.field("observed_value", pa.string(), nullable=False),
    pa.field("expected_constraint", pa.string(), nullable=False),
    pa.field("provenance", pa.string(), nullable=False),
    pa.field("explanation", pa.string(), nullable=False),
])


@dataclass(frozen=True)
class RawPriceStorageRow:
    trading_date: date
    security_id: str
    universe_ticker: str
    historical_symbol: str
    historical_isin: str
    series: str
    open: Decimal
    high: Decimal
    low: Decimal
    close: Decimal
    volume: int
    previous_close: Decimal | None
    source_archive: str
    source_archive_sha256: str
    source_row_number: int
    identity_policy: str
    identity_status: str
    quality_status: str
    corporate_action_coverage: str
    adjustment_eligibility: str
    research_readiness: str


@dataclass(frozen=True)
class ReadinessStorageRow:
    trading_date: date
    security_id: str
    universe_ticker: str
    identity_policy: str
    cell_state: str
    raw_valid: bool
    identity_status: str
    corporate_action_coverage: str
    adjustment_eligibility: str
    research_readiness: str
    historical_symbol: str | None
    historical_isin: str | None
    source_archive: str | None
    source_row_number: int | None


@dataclass(frozen=True)
class QualityFindingStorageRow:
    finding_id: str
    identity_policy: str
    code: str
    severity: str
    disposition: str
    security_id: str | None
    universe_ticker: str | None
    historical_symbol: str | None
    historical_isin: str | None
    trading_date: date
    field: str
    observed_value: str
    expected_constraint: str
    provenance: str
    explanation: str


def _exact_decimal128(val: Decimal | None, field: str, allow_none: bool = False) -> Decimal | None:
    if val is None:
        if allow_none:
            return None
        raise ValueError(f"missing required decimal field {field!r}")
    if type(val) is not Decimal or not val.is_finite():
        raise ValueError(f"{field!r} must be a finite Decimal, got {val!r}")
    if val < 0:
        raise ValueError(f"{field!r} must be non-negative, got {val!r}")
    try:
        quant = val.quantize(_PRICE_SCALE)
    except InvalidOperation as exc:
        raise ValueError(f"{field!r} overflows decimal128(18, 4): {val!r}") from exc
    if quant != val:
        raise ValueError(f"{field!r} would silently round {val!r} to {quant!r}")
    if abs(quant) >= Decimal("1e14"):
        raise ValueError(f"{field!r} overflows decimal128(18, 4): {val!r}")
    return quant


def _validate_volume(val: int, field: str = "volume") -> int:
    if type(val) is not int or val < 0 or val > _MAX_INT64:
        raise ValueError(f"{field!r} must be int in [0, {_MAX_INT64}], got {val!r}")
    return val


def _validate_and_sort(rows: list[RawPriceStorageRow] | tuple[RawPriceStorageRow, ...]) -> list[RawPriceStorageRow]:
    ordered = sorted(rows, key=lambda r: (r.trading_date, r.universe_ticker, r.security_id))
    seen_keys: set[tuple[date, str]] = set()
    for r in ordered:
        if type(r.trading_date) is not date:
            raise ValueError(f"invalid trading_date: {r.trading_date!r}")
        if r.universe_ticker in _QUARANTINED_TICKERS:
            raise ValueError(f"quarantined ticker forbidden in validated raw dataset: {r.universe_ticker!r}")
        if r.corporate_action_coverage != "unknown":
            raise ValueError(f"unverified corporate_action_coverage forbidden: {r.corporate_action_coverage!r}")
        if r.research_readiness != "not_ready":
            raise ValueError(f"unverified research_readiness forbidden: {r.research_readiness!r}")
        key = (r.trading_date, r.universe_ticker)
        if key in seen_keys:
            raise ValueError(f"duplicate (trading_date, universe_ticker) key: {key!r}")
        seen_keys.add(key)
        _exact_decimal128(r.open, "open")
        _exact_decimal128(r.high, "high")
        _exact_decimal128(r.low, "low")
        _exact_decimal128(r.close, "close")
        _exact_decimal128(r.previous_close, "previous_close", allow_none=True)
        _validate_volume(r.volume)
        if type(r.source_row_number) is not int or r.source_row_number < 1 or r.source_row_number > _MAX_INT64:
            raise ValueError(f"invalid source_row_number: {r.source_row_number!r}")
    return ordered


def _atomic_write_parquet(table: pa.Table, dest: Path) -> tuple[str, int]:
    dest = Path(dest)
    dest.parent.mkdir(parents=True, exist_ok=True)
    fd, tmp_name = tempfile.mkstemp(prefix=".pq-", suffix=".parquet.part", dir=dest.parent)
    os.close(fd)
    tmp_path = Path(tmp_name)
    try:
        pq.write_table(table, tmp_path, compression="zstd", use_dictionary=True)
        os.replace(tmp_path, dest)
    except Exception:
        if tmp_path.exists():
            tmp_path.unlink()
        raise
    data = dest.read_bytes()
    return hashlib.sha256(data).hexdigest(), len(data)


def _atomic_write_bytes(data: bytes, dest: Path, prefix: str = ".tmp-") -> str:
    dest = Path(dest)
    dest.parent.mkdir(parents=True, exist_ok=True)
    fd, tmp_name = tempfile.mkstemp(prefix=prefix, suffix=".part", dir=dest.parent)
    os.close(fd)
    tmp_path = Path(tmp_name)
    try:
        tmp_path.write_bytes(data)
        os.replace(tmp_path, dest)
    except Exception:
        if tmp_path.exists():
            tmp_path.unlink()
        raise
    return hashlib.sha256(data).hexdigest()


def _sha256_file(path: Path) -> str:
    return hashlib.sha256(path.read_bytes()).hexdigest()


def rows_to_arrow_table(rows: list[RawPriceStorageRow] | tuple[RawPriceStorageRow, ...]) -> pa.Table:
    ordered = _validate_and_sort(rows)
    cols: dict[str, list] = {f.name: [] for f in RAW_PRICES_ARROW_SCHEMA}
    for r in ordered:
        cols["trading_date"].append(r.trading_date)
        cols["security_id"].append(r.security_id)
        cols["universe_ticker"].append(r.universe_ticker)
        cols["historical_symbol"].append(r.historical_symbol)
        cols["historical_isin"].append(r.historical_isin)
        cols["series"].append(r.series)
        cols["open"].append(_exact_decimal128(r.open, "open"))
        cols["high"].append(_exact_decimal128(r.high, "high"))
        cols["low"].append(_exact_decimal128(r.low, "low"))
        cols["close"].append(_exact_decimal128(r.close, "close"))
        cols["volume"].append(r.volume)
        cols["previous_close"].append(_exact_decimal128(r.previous_close, "previous_close", allow_none=True))
        cols["source_archive"].append(r.source_archive)
        cols["source_archive_sha256"].append(r.source_archive_sha256)
        cols["source_row_number"].append(r.source_row_number)
        cols["identity_policy"].append(r.identity_policy)
        cols["identity_status"].append(r.identity_status)
        cols["quality_status"].append(r.quality_status)
        cols["corporate_action_coverage"].append(r.corporate_action_coverage)
        cols["adjustment_eligibility"].append(r.adjustment_eligibility)
        cols["research_readiness"].append(r.research_readiness)
    return pa.table(cols, schema=RAW_PRICES_ARROW_SCHEMA)


def write_raw_prices_parquet(
    rows: list[RawPriceStorageRow] | tuple[RawPriceStorageRow, ...],
    dest: Path,
) -> tuple[str, int]:
    """Atomically write validated raw prices to Parquet. Returns (sha256, byte_size)."""
    return _atomic_write_parquet(rows_to_arrow_table(rows), dest)


def read_raw_prices_parquet(path: Path) -> list[RawPriceStorageRow]:
    """Read and schema-validate a raw prices Parquet file."""
    table = pq.read_table(Path(path))
    if not table.schema.equals(RAW_PRICES_ARROW_SCHEMA, check_metadata=False):
        raise ValueError(f"unexpected Parquet schema: {table.schema}")
    return [RawPriceStorageRow(**row) for row in table.to_pylist()]


def write_readiness_parquet(
    rows: list[ReadinessStorageRow] | tuple[ReadinessStorageRow, ...],
    dest: Path,
) -> tuple[str, int]:
    """Atomically write stock-session readiness cells (all 5 dimensions) to Parquet."""
    ordered = sorted(rows, key=lambda r: (r.trading_date, r.universe_ticker, r.security_id))
    seen: set[tuple[date, str, str]] = set()
    cols: dict[str, list] = {f.name: [] for f in READINESS_ARROW_SCHEMA}
    for r in ordered:
        if type(r.trading_date) is not date:
            raise ValueError(f"invalid trading_date: {r.trading_date!r}")
        if type(r.raw_valid) is not bool:
            raise ValueError(f"raw_valid must be bool, got {r.raw_valid!r}")
        key = (r.trading_date, r.universe_ticker, r.identity_policy)
        if key in seen:
            raise ValueError(f"duplicate readiness key: {key!r}")
        seen.add(key)
        for name in cols:
            cols[name].append(getattr(r, name))
    table = pa.table(cols, schema=READINESS_ARROW_SCHEMA)
    return _atomic_write_parquet(table, dest)


def read_readiness_parquet(path: Path) -> list[ReadinessStorageRow]:
    """Read and schema-validate a readiness Parquet file."""
    table = pq.read_table(Path(path))
    if not table.schema.equals(READINESS_ARROW_SCHEMA, check_metadata=False):
        raise ValueError(f"unexpected readiness Parquet schema: {table.schema}")
    return [ReadinessStorageRow(**row) for row in table.to_pylist()]


def write_quality_findings_parquet(
    rows: list[QualityFindingStorageRow] | tuple[QualityFindingStorageRow, ...],
    dest: Path,
) -> tuple[str, int]:
    """Atomically write quality findings (policy-scoped) to Parquet."""
    ordered = sorted(rows, key=lambda r: (r.identity_policy, r.trading_date, r.security_id or "", r.code, r.finding_id))
    seen: set[str] = set()
    cols: dict[str, list] = {f.name: [] for f in QUALITY_FINDING_ARROW_SCHEMA}
    for r in ordered:
        if type(r.trading_date) is not date:
            raise ValueError(f"invalid trading_date: {r.trading_date!r}")
        if r.finding_id in seen:
            raise ValueError(f"duplicate finding_id: {r.finding_id!r}")
        seen.add(r.finding_id)
        for name in cols:
            cols[name].append(getattr(r, name))
    table = pa.table(cols, schema=QUALITY_FINDING_ARROW_SCHEMA)
    return _atomic_write_parquet(table, dest)


def read_quality_findings_parquet(path: Path) -> list[QualityFindingStorageRow]:
    """Read and schema-validate a quality findings Parquet file."""
    table = pq.read_table(Path(path))
    if not table.schema.equals(QUALITY_FINDING_ARROW_SCHEMA, check_metadata=False):
        raise ValueError(f"unexpected findings Parquet schema: {table.schema}")
    return [QualityFindingStorageRow(**row) for row in table.to_pylist()]


def write_dataset_manifest(payload: dict, dest: Path) -> str:
    """Atomically write deterministic JSON manifest. Returns SHA-256 of bytes written."""
    encoded = (json.dumps(payload, indent=2, sort_keys=True) + "\n").encode("utf-8")
    return _atomic_write_bytes(encoded, Path(dest), prefix=".manifest-")


def _validate_generation_id(generation_id: str) -> None:
    if not isinstance(generation_id, str) or not generation_id:
        raise ValueError("generation_id must be a non-empty string")
    if "/" in generation_id or "\\" in generation_id or ".." in generation_id or generation_id.startswith("."):
        raise ValueError(f"unsafe generation_id: {generation_id!r}")


@contextmanager
def _publication_lock(lock_path: Path) -> Iterator[Path]:
    """Cross-process OS-managed exclusive lock (auto-released on crash).

    Uses ``msvcrt.locking(LK_NBLCK)`` on Windows and ``fcntl.flock(LOCK_EX|LOCK_NB)``
    on POSIX. Never leaves a stale lock after abnormal process termination and
    never removes another active writer's lock.
    """
    lock_path.parent.mkdir(parents=True, exist_ok=True)
    handle = lock_path.open("a+b")
    locked = False
    try:
        handle.seek(0)
        if os.name == "nt":
            import msvcrt

            try:
                msvcrt.locking(handle.fileno(), msvcrt.LK_NBLCK, 1)
            except OSError as exc:
                raise RuntimeError(f"concurrent publication lock active: {lock_path}") from exc
        else:  # pragma: no cover - POSIX path tested on Linux CI
            import fcntl

            try:
                fcntl.flock(handle.fileno(), fcntl.LOCK_EX | fcntl.LOCK_NB)
            except BlockingIOError as exc:
                raise RuntimeError(f"concurrent publication lock active: {lock_path}") from exc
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
                else:  # pragma: no cover
                    import fcntl

                    fcntl.flock(handle.fileno(), fcntl.LOCK_UN)
            except OSError:
                pass
        handle.close()


_UNSET = object()


def publish_dataset_generation(
    base_dir: Path,
    generation_id: str,
    writers: dict[str, Callable[[Path], None]],
    manifest_metadata: dict,
    expected_parent_generation: object = _UNSET,
) -> dict:
    """Atomically publish an immutable dataset generation and swap ``current.json``.

    All artifacts are written and checksummed inside a private staging directory
    before promotion under ``base_dir/generations/<generation_id>``. An
    OS-managed ``base_dir/.publish.lock`` file prevents concurrent publication
    races and auto-releases if a writer crashes. If ``expected_parent_generation``
    is supplied, verifies inside the lock that ``current.json`` still points to
    that generation (or does not exist when ``None``) so stale writers cannot
    silently drop accepted observations.
    """
    _validate_generation_id(generation_id)
    base_dir = Path(base_dir)
    base_dir.mkdir(parents=True, exist_ok=True)
    gens_dir = base_dir / "generations"
    gens_dir.mkdir(parents=True, exist_ok=True)
    lock_path = base_dir / ".publish.lock"

    with _publication_lock(lock_path):
        if expected_parent_generation is not _UNSET:
            cur_ptr = base_dir / "current.json"
            active_gen: str | None = None
            if cur_ptr.is_file():
                active_gen = json.loads(cur_ptr.read_text(encoding="utf-8")).get("generation_id")
            if active_gen != expected_parent_generation:
                raise RuntimeError(
                    f"stale parent generation: expected {expected_parent_generation!r}, active is {active_gen!r}"
                )
        staging = gens_dir / f".staging-{generation_id}-{uuid.uuid4().hex}"
        staging.mkdir(parents=True, exist_ok=False)
        target = gens_dir / generation_id
        try:
            artifacts: dict[str, dict] = {}
            for rel_path in sorted(writers):
                norm = Path(rel_path)
                if norm.is_absolute() or ".." in norm.parts:
                    raise ValueError(f"unsafe artifact path: {rel_path!r}")
                out_path = staging / norm
                out_path.parent.mkdir(parents=True, exist_ok=True)
                writers[rel_path](out_path)
                if not out_path.is_file():
                    raise RuntimeError(f"writer did not produce artifact: {rel_path!r}")
                raw = out_path.read_bytes()
                artifacts[rel_path] = {
                    "path": rel_path.replace("\\", "/"),
                    "sha256": hashlib.sha256(raw).hexdigest(),
                    "bytes": len(raw),
                }

            manifest = dict(manifest_metadata)
            manifest["schema_version"] = STORAGE_SCHEMA_VERSION
            manifest["generation_id"] = generation_id
            manifest["artifacts"] = artifacts
            manifest_sha = write_dataset_manifest(manifest, staging / "manifest.json")

            if target.exists():
                existing_manifest = target / "manifest.json"
                if existing_manifest.is_file() and _sha256_file(existing_manifest) == manifest_sha:
                    # Idempotent republication of an identical generation
                    shutil.rmtree(staging, ignore_errors=True)
                else:
                    raise FileExistsError(f"immutable generation already exists with different content: {generation_id!r}")
            else:
                os.replace(staging, target)

            pointer = {
                "generation_id": generation_id,
                "manifest_path": f"generations/{generation_id}/manifest.json",
                "manifest_sha256": manifest_sha,
            }
            pointer_bytes = (json.dumps(pointer, indent=2, sort_keys=True) + "\n").encode("utf-8")
            _atomic_write_bytes(pointer_bytes, base_dir / "current.json", prefix=".current-")
            return pointer
        except Exception:
            if staging.exists():
                shutil.rmtree(staging, ignore_errors=True)
            raise


def verify_published_generation(base_dir: Path) -> dict:
    """Verify active ``current.json`` pointer, manifest checksum, and every artifact."""
    base_dir = Path(base_dir)
    ptr_path = base_dir / "current.json"
    if not ptr_path.is_file():
        raise FileNotFoundError(f"missing active dataset pointer: {ptr_path}")
    try:
        ptr = json.loads(ptr_path.read_text(encoding="utf-8"))
    except json.JSONDecodeError as exc:
        raise ValueError(f"corrupt current.json pointer: {ptr_path}") from exc
    if not isinstance(ptr, dict) or not {"generation_id", "manifest_path", "manifest_sha256"}.issubset(ptr):
        raise ValueError(f"malformed current.json pointer: {ptr!r}")

    gen_id = ptr["generation_id"]
    _validate_generation_id(gen_id)
    manifest_path = base_dir / ptr["manifest_path"]
    if not manifest_path.is_file():
        raise FileNotFoundError(f"missing manifest for generation {gen_id!r}: {manifest_path}")
    actual_m_sha = _sha256_file(manifest_path)
    if actual_m_sha != ptr["manifest_sha256"]:
        raise ValueError(f"manifest checksum mismatch: expected {ptr['manifest_sha256']}, got {actual_m_sha}")

    try:
        manifest = json.loads(manifest_path.read_text(encoding="utf-8"))
    except json.JSONDecodeError as exc:
        raise ValueError(f"corrupt manifest JSON: {manifest_path}") from exc
    if not isinstance(manifest, dict) or "artifacts" not in manifest or not isinstance(manifest["artifacts"], dict):
        raise ValueError(f"malformed manifest structure: {manifest_path}")

    gen_dir = manifest_path.parent
    for name, info in sorted(manifest["artifacts"].items()):
        art_path = gen_dir / info["path"]
        if not art_path.is_file():
            raise FileNotFoundError(f"missing artifact {name!r}: {art_path}")
        raw = art_path.read_bytes()
        if len(raw) != info["bytes"]:
            raise ValueError(f"byte-size mismatch for {name!r}: expected {info['bytes']}, got {len(raw)}")
        got_sha = hashlib.sha256(raw).hexdigest()
        if got_sha != info["sha256"]:
            raise ValueError(f"checksum mismatch for {name!r}: expected {info['sha256']}, got {got_sha}")
    return manifest