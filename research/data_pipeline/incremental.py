"""Incremental daily market data update pipeline (Phase 1C.7).

Reuses all validated Singularity production components:
- ``bhavcopy.validate_archive`` for ZIP security & schema checks
- ``normalization.normalize_archive_bytes`` for exact-Decimal parsing
- ``identity.IdentityRegistry`` for temporal & strict PIT resolution
- ``quality.CausalAnomalyTracker`` & ``validate_ohlcv_record`` for diagnostics
- ``storage.publish_dataset_generation`` & ``verify_published_generation``
- ``export.export_contract1_csv`` for raw Contract 1 CSV output

Never performs network acquisition, never modifies historical raw archives or
approved historical configurations, never publishes ``data/prices.csv``, and
never labels raw observations as certified adjusted research prices.
"""

from __future__ import annotations

import argparse
from collections import defaultdict
from dataclasses import asdict, dataclass, field
from datetime import date
from decimal import Decimal
from enum import Enum
import hashlib
import json
from pathlib import Path
import shutil
import sys
from typing import Sequence

from research.data_pipeline.bhavcopy import ArchiveFormat, validate_archive
from research.data_pipeline.export import export_contract1_csv
from research.data_pipeline.identity import IdentityRegistry, ResolutionStatus
from research.data_pipeline.normalization import normalize_archive_bytes
from research.data_pipeline.quality import (
    CausalAnomalyTracker,
    ObservationInput,
    QUARANTINED_TICKERS,
    QualityThresholds,
    classify_cell_readiness,
    validate_ohlcv_record,
)
from research.data_pipeline.storage import (
    QualityFindingStorageRow,
    RawPriceStorageRow,
    ReadinessStorageRow,
    publish_dataset_generation,
    read_quality_findings_parquet,
    read_raw_prices_parquet,
    read_readiness_parquet,
    verify_published_generation,
    write_quality_findings_parquet,
    write_raw_prices_parquet,
    write_readiness_parquet,
)
from research.data_pipeline.trading_calendar import TradingCalendar


INCREMENTAL_SCHEMA_VERSION = 1
_PRICE_SCALE = Decimal("0.0001")


class ExtensionSessionType(str, Enum):
    VERIFIED_TRADING = "verified_trading"
    SPECIAL_SESSION = "special_session"
    EXCHANGE_HOLIDAY = "exchange_holiday"
    EXCEPTIONAL_CLOSURE = "exceptional_closure"
    UNKNOWN = "unknown"


class UpdateStatus(str, Enum):
    PLANNED = "planned"
    VALIDATED = "validated"
    APPLIED = "applied"
    NO_OP_DUPLICATE = "no_op_duplicate"
    REJECTED_CONFLICT = "rejected_conflict"
    REJECTED_CALENDAR = "rejected_calendar"
    REJECTED_DELIVERY = "rejected_delivery"
    REJECTED_IDENTITY = "rejected_identity"


@dataclass(frozen=True)
class CalendarExtensionEntry:
    trading_date: date
    session_type: ExtensionSessionType
    evidence: str
    description: str = ""


@dataclass(frozen=True)
class CalendarExtension:
    version: str
    entries: tuple[CalendarExtensionEntry, ...] = ()

    def classify(self, target_date: date, base_calendar: TradingCalendar | None = None) -> tuple[ExtensionSessionType, str]:
        """Classify date using explicit extension entries first, then base historical calendar.

        Any date outside the approved historical calendar without an explicit
        extension entry fails closed as ``UNKNOWN``.
        """
        for entry in self.entries:
            if entry.trading_date == target_date:
                if not entry.evidence.strip():
                    return ExtensionSessionType.UNKNOWN, "missing_evidence"
                return entry.session_type, entry.evidence
        if base_calendar is not None:
            try:
                if base_calendar.is_trading_day(target_date):
                    return ExtensionSessionType.VERIFIED_TRADING, "historical_calendar"
                return ExtensionSessionType.EXCHANGE_HOLIDAY, "historical_calendar"
            except Exception:
                pass
        return ExtensionSessionType.UNKNOWN, "unverified_future_date"

    def fingerprint(self) -> str:
        payload = {
            "version": self.version,
            "entries": sorted(
                (e.trading_date.isoformat(), e.session_type.value, e.evidence)
                for e in self.entries
            ),
        }
        return hashlib.sha256(json.dumps(payload, sort_keys=True).encode("utf-8")).hexdigest()[:16]


@dataclass(frozen=True)
class LocalDelivery:
    trading_date: date
    archive_path: Path
    source_format: ArchiveFormat
    expected_sha256: str
    delivery_provenance: str
    authorization_ref: str
    source_filename: str | None = None

    def resolved_filename(self) -> str:
        return self.source_filename or Path(self.archive_path).name


@dataclass(frozen=True)
class UpdateRequest:
    dataset_dir: Path
    deliveries: tuple[LocalDelivery, ...]
    identity_registry: IdentityRegistry
    calendar_extension: CalendarExtension = field(default_factory=lambda: CalendarExtension(version="none"))
    base_calendar: TradingCalendar | None = None
    dry_run: bool = False
    allow_empty_noop: bool = True
    thresholds: QualityThresholds = field(default_factory=QualityThresholds)


@dataclass(frozen=True)
class UpdatePlan:
    parent_generation: str | None
    target_generation: str
    requested_dates: tuple[date, ...]
    accepted_deliveries: tuple[str, ...]
    rejected_calendar_dates: tuple[date, ...]
    calendar_extension_version: str
    corporate_action_coverage: str = "unknown"
    research_readiness: str = "not_ready"


@dataclass(frozen=True)
class UpdateResult:
    status: UpdateStatus
    parent_generation: str | None
    resulting_generation: str | None
    requested_dates: tuple[date, ...]
    added_retro_rows: int = 0
    added_pit_rows: int = 0
    duplicate_rows: int = 0
    conflict_count: int = 0
    identity_exclusions: int = 0
    retro_findings_count: int = 0
    pit_findings_count: int = 0
    raw_archives_read: int = 0
    corporate_action_coverage: str = "unknown"
    research_readiness: str = "not_ready"
    errors: tuple[str, ...] = ()
    blockers: tuple[str, ...] = ()
    content_digest: str = ""


def _finding_id(policy: str, code: str, d: date, sec_id: str | None, field_name: str, prov: str) -> str:
    raw = f"{policy}|{code}|{d.isoformat()}|{sec_id or ''}|{field_name}|{prov}".encode("utf-8")
    return hashlib.sha256(raw).hexdigest()[:24]


def _sha256_bytes(data: bytes) -> str:
    return hashlib.sha256(data).hexdigest()


def _deterministic_generation_id(
    parent_gen: str | None,
    deliveries: Sequence[LocalDelivery],
    cal_ext: CalendarExtension,
    registry: IdentityRegistry,
) -> str:
    id_fp = hashlib.sha256(
        json.dumps(
            sorted(
                (m.security_id, m.universe_ticker, m.historical_symbol, m.historical_isin, m.valid_from.isoformat())
                for m in registry.mappings
            ),
            sort_keys=True,
        ).encode("utf-8")
    ).hexdigest()[:12]
    payload = {
        "parent": parent_gen or "GENESIS",
        "deliveries": sorted((d.trading_date.isoformat(), d.expected_sha256.lower(), d.source_format.value) for d in deliveries),
        "cal_fp": cal_ext.fingerprint(),
        "id_fp": id_fp,
    }
    digest = hashlib.sha256(json.dumps(payload, sort_keys=True).encode("utf-8")).hexdigest()[:12]
    return f"inc-{digest}"


def _rows_equal_ohlcv_identity(a: RawPriceStorageRow, b: RawPriceStorageRow) -> bool:
    return (
        a.security_id == b.security_id
        and a.universe_ticker == b.universe_ticker
        and a.historical_symbol == b.historical_symbol
        and a.historical_isin == b.historical_isin
        and a.series == b.series
        and a.open == b.open
        and a.high == b.high
        and a.low == b.low
        and a.close == b.close
        and a.volume == b.volume
        and a.previous_close == b.previous_close
    )


def _compute_content_digest(
    retro_prices: Sequence[RawPriceStorageRow],
    pit_prices: Sequence[RawPriceStorageRow],
    retro_readiness: Sequence[ReadinessStorageRow],
    pit_readiness: Sequence[ReadinessStorageRow],
    findings: Sequence[QualityFindingStorageRow],
) -> str:
    """Canonical SHA-256 content digest excluding execution timestamps."""
    h = hashlib.sha256()
    for label, rows in (
        ("retro_p", sorted(retro_prices, key=lambda r: (r.trading_date, r.universe_ticker))),
        ("pit_p", sorted(pit_prices, key=lambda r: (r.trading_date, r.universe_ticker))),
    ):
        h.update(label.encode("utf-8"))
        for r in rows:
            pc = "" if r.previous_close is None else format(r.previous_close.quantize(_PRICE_SCALE), "f")
            h.update(
                f"|{r.trading_date.isoformat()},{r.security_id},{r.universe_ticker},{r.historical_symbol},{r.historical_isin},{r.series},"
                f"{format(r.open.quantize(_PRICE_SCALE), 'f')},{format(r.high.quantize(_PRICE_SCALE), 'f')},"
                f"{format(r.low.quantize(_PRICE_SCALE), 'f')},{format(r.close.quantize(_PRICE_SCALE), 'f')},{r.volume},{pc}".encode("utf-8")
            )
    for label, rows in (
        ("retro_r", sorted(retro_readiness, key=lambda r: (r.trading_date, r.universe_ticker))),
        ("pit_r", sorted(pit_readiness, key=lambda r: (r.trading_date, r.universe_ticker))),
    ):
        h.update(label.encode("utf-8"))
        for r in rows:
            h.update(
                f"|{r.trading_date.isoformat()},{r.security_id},{r.cell_state},{r.raw_valid},{r.identity_status},{r.adjustment_eligibility}".encode("utf-8")
            )
    h.update(b"findings")
    for f in sorted(findings, key=lambda x: (x.identity_policy, x.trading_date, x.security_id or "", x.code, x.finding_id)):
        h.update(f"|{f.identity_policy},{f.finding_id},{f.code},{f.severity},{f.observed_value}".encode("utf-8"))
    return h.hexdigest()


def _recompute_findings(
    policy: str,
    price_rows: Sequence[RawPriceStorageRow],
    thresholds: QualityThresholds,
) -> list[QualityFindingStorageRow]:
    """Deterministically evaluate causal quality findings in chronological order."""
    tracker = CausalAnomalyTracker(thresholds)
    out: list[QualityFindingStorageRow] = []
    ordered = sorted(price_rows, key=lambda r: (r.trading_date, r.security_id, r.universe_ticker))
    for r in ordered:
        obs = ObservationInput(
            trading_date=r.trading_date,
            security_id=r.security_id,
            historical_symbol=r.historical_symbol,
            historical_isin=r.historical_isin,
            trading_series=r.series,
            open=r.open,
            high=r.high,
            low=r.low,
            close=r.close,
            volume=r.volume,
            provenance=f"{r.source_archive}#{r.source_row_number}",
        )
        _, f_val = validate_ohlcv_record(obs)
        f_stat = tracker.observe(r.security_id, obs, contiguous_session=True)
        for f in list(f_val) + list(f_stat):
            out.append(
                QualityFindingStorageRow(
                    finding_id=_finding_id(policy, f.code, f.trading_date, f.security_id, f.field, f.provenance),
                    identity_policy=policy,
                    code=f.code,
                    severity=f.severity.value,
                    disposition=f.disposition.value,
                    security_id=f.security_id,
                    universe_ticker=r.universe_ticker,
                    historical_symbol=f.historical_symbol,
                    historical_isin=f.historical_isin,
                    trading_date=f.trading_date,
                    field=f.field,
                    observed_value=f.observed_value,
                    expected_constraint=f.expected_constraint,
                    provenance=f.provenance,
                    explanation=f.explanation,
                )
            )
    return out


def _load_active_state(
    dataset_dir: Path,
) -> tuple[str | None, dict[tuple[date, str], RawPriceStorageRow], dict[tuple[date, str], RawPriceStorageRow], dict[tuple[date, str], ReadinessStorageRow], dict[tuple[date, str], ReadinessStorageRow]]:
    cur = dataset_dir / "current.json"
    if not cur.is_file():
        return None, {}, {}, {}, {}
    manifest = verify_published_generation(dataset_dir)
    gen_id = manifest["generation_id"]
    gen_dir = dataset_dir / "generations" / gen_id

    retro_p = {(r.trading_date, r.universe_ticker): r for r in read_raw_prices_parquet(gen_dir / "raw/prices_retrospective_raw.parquet")}
    pit_p = {(r.trading_date, r.universe_ticker): r for r in read_raw_prices_parquet(gen_dir / "raw/prices_strict_pit_raw.parquet")}
    retro_r = {(r.trading_date, r.universe_ticker): r for r in read_readiness_parquet(gen_dir / "audit/readiness_retrospective.parquet")}
    pit_r = {(r.trading_date, r.universe_ticker): r for r in read_readiness_parquet(gen_dir / "audit/readiness_strict_pit.parquet")}
    return gen_id, retro_p, pit_p, retro_r, pit_r


def plan_update(request: UpdateRequest) -> UpdatePlan:
    """Create a deterministic update plan without modifying any storage state."""
    cur_path = request.dataset_dir / "current.json"
    parent_gen: str | None = None
    if cur_path.is_file():
        parent_gen = verify_published_generation(request.dataset_dir)["generation_id"]

    req_dates = tuple(sorted({d.trading_date for d in request.deliveries}))
    accepted: list[str] = []
    rejected_cal: list[date] = []
    for d in sorted(request.deliveries, key=lambda x: (x.trading_date, x.resolved_filename())):
        stype, _ = request.calendar_extension.classify(d.trading_date, request.base_calendar)
        if stype in (ExtensionSessionType.VERIFIED_TRADING, ExtensionSessionType.SPECIAL_SESSION):
            accepted.append(d.resolved_filename())
        else:
            rejected_cal.append(d.trading_date)

    target_gen = _deterministic_generation_id(parent_gen, request.deliveries, request.calendar_extension, request.identity_registry)
    return UpdatePlan(
        parent_generation=parent_gen,
        target_generation=target_gen,
        requested_dates=req_dates,
        accepted_deliveries=tuple(accepted),
        rejected_calendar_dates=tuple(sorted(set(rejected_cal))),
        calendar_extension_version=request.calendar_extension.version,
    )


def run_incremental_update(request: UpdateRequest) -> UpdateResult:
    """Validate, merge, evaluate quality, and optionally publish a new generation.

    Never reads historical raw archives — only the active generation's compact
    Parquet files plus the newly delivered local archives.
    """
    dataset_dir = Path(request.dataset_dir)
    req_dates = tuple(sorted({d.trading_date for d in request.deliveries}))

    # 1. Load active generation (no historical raw ZIP reads)
    parent_gen, retro_p, pit_p, retro_r, pit_r = _load_active_state(dataset_dir)

    # 2. Validate calendar authorization & delivery integrity before any merge
    errors: list[str] = []
    for dlv in sorted(request.deliveries, key=lambda x: (x.trading_date, x.resolved_filename())):
        if type(dlv.trading_date) is not date:
            return UpdateResult(
                status=UpdateStatus.REJECTED_DELIVERY,
                parent_generation=parent_gen,
                resulting_generation=parent_gen,
                requested_dates=req_dates,
                errors=(f"Invalid trading_date: {dlv.trading_date!r}",),
            )
        stype, reason = request.calendar_extension.classify(dlv.trading_date, request.base_calendar)
        if stype not in (ExtensionSessionType.VERIFIED_TRADING, ExtensionSessionType.SPECIAL_SESSION):
            return UpdateResult(
                status=UpdateStatus.REJECTED_CALENDAR,
                parent_generation=parent_gen,
                resulting_generation=parent_gen,
                requested_dates=req_dates,
                errors=(f"Calendar rejected {dlv.trading_date.isoformat()}: {stype.value} ({reason})",),
                blockers=("calendar_unverified",),
            )
        if not dlv.authorization_ref.strip() or not dlv.delivery_provenance.strip():
            return UpdateResult(
                status=UpdateStatus.REJECTED_DELIVERY,
                parent_generation=parent_gen,
                resulting_generation=parent_gen,
                requested_dates=req_dates,
                errors=(f"Missing authorization or provenance metadata for {dlv.resolved_filename()}",),
            )
        ap = Path(dlv.archive_path)
        if not ap.is_file():
            return UpdateResult(
                status=UpdateStatus.REJECTED_DELIVERY,
                parent_generation=parent_gen,
                resulting_generation=parent_gen,
                requested_dates=req_dates,
                errors=(f"Missing delivery archive: {ap}",),
            )

    # Build fast lookup of configured securities from registry
    isin_to_meta: dict[str, tuple[str, str]] = {}
    for m in request.identity_registry.mappings:
        isin_to_meta[m.historical_isin] = (m.security_id, m.universe_ticker)

    added_retro = 0
    added_pit = 0
    duplicates = 0
    conflicts = 0
    exclusions = 0
    archives_read = 0
    blockers: list[str] = ["corporate_action_coverage_unknown"]

    # 3. Validate, normalize, resolve, and merge each delivered archive
    for dlv in sorted(request.deliveries, key=lambda x: (x.trading_date, x.resolved_filename())):
        raw_bytes = Path(dlv.archive_path).read_bytes()
        archives_read += 1
        actual_sha = _sha256_bytes(raw_bytes)
        if actual_sha.lower() != dlv.expected_sha256.lower():
            return UpdateResult(
                status=UpdateStatus.REJECTED_DELIVERY,
                parent_generation=parent_gen,
                resulting_generation=parent_gen,
                requested_dates=req_dates,
                raw_archives_read=archives_read,
                errors=(f"SHA-256 mismatch for {dlv.resolved_filename()}: expected {dlv.expected_sha256}, got {actual_sha}",),
            )
        val = validate_archive(raw_bytes, dlv.trading_date, dlv.source_format)
        if not val.ok:
            return UpdateResult(
                status=UpdateStatus.REJECTED_DELIVERY,
                parent_generation=parent_gen,
                resulting_generation=parent_gen,
                requested_dates=req_dates,
                raw_archives_read=archives_read,
                errors=(f"Archive validation failed for {dlv.resolved_filename()}: {val.error_classification} ({val.message})",),
            )
        norm = normalize_archive_bytes(
            data=raw_bytes,
            target_date=dlv.trading_date,
            source_format=dlv.source_format,
            source_archive=f"intake/{dlv.resolved_filename()}",
            expected_sha256=actual_sha,
        )
        if not norm.ok:
            return UpdateResult(
                status=UpdateStatus.REJECTED_DELIVERY,
                parent_generation=parent_gen,
                resulting_generation=parent_gen,
                requested_dates=req_dates,
                raw_archives_read=archives_read,
                errors=(f"Normalization failed for {dlv.resolved_filename()}: {norm.fatal_error}",),
            )

        for rec in norm.records:
            meta = isin_to_meta.get(rec.isin)
            if meta is None:
                exclusions += 1
                continue
            sec_id, tkr = meta
            if tkr in QUARANTINED_TICKERS:
                exclusions += 1
                for target_r, pol in ((retro_r, "retrospective"), (pit_r, "strict_pit")):
                    target_r[(rec.date, tkr)] = ReadinessStorageRow(
                        trading_date=rec.date,
                        security_id=sec_id,
                        universe_ticker=tkr,
                        identity_policy=pol,
                        cell_state="quarantined",
                        raw_valid=True,
                        identity_status="quarantined",
                        corporate_action_coverage="unknown",
                        adjustment_eligibility="ineligible_identity_blocked",
                        research_readiness="not_ready",
                        historical_symbol=None,
                        historical_isin=None,
                        source_archive=None,
                        source_row_number=None,
                    )
                continue

            obs = ObservationInput(
                trading_date=rec.date,
                security_id=sec_id,
                historical_symbol=rec.historical_symbol,
                historical_isin=rec.isin,
                trading_series=rec.series,
                open=rec.open,
                high=rec.high,
                low=rec.low,
                close=rec.close,
                volume=rec.volume,
                provenance=f"{rec.source_archive}#{rec.source_row_number}",
            )
            ok, _ = validate_ohlcv_record(obs)
            if not ok:
                exclusions += 1
                continue

            # Retrospective resolution
            res_retro = request.identity_registry.resolve(rec.date, "NSE", rec.historical_symbol, rec.isin, rec.series)
            cr_retro = classify_cell_readiness(rec.date, sec_id, tkr, ok, res_retro.status.value, rec.series, 0)
            retro_r[(rec.date, tkr)] = ReadinessStorageRow(
                trading_date=rec.date,
                security_id=sec_id,
                universe_ticker=tkr,
                identity_policy="retrospective",
                cell_state="resolved_raw_valid" if res_retro.status is ResolutionStatus.RESOLVED else res_retro.status.value,
                raw_valid=ok,
                identity_status=res_retro.status.value,
                corporate_action_coverage="unknown",
                adjustment_eligibility=cr_retro.adjustment_eligibility.value,
                research_readiness="not_ready",
                historical_symbol=rec.historical_symbol,
                historical_isin=rec.isin,
                source_archive=rec.source_archive,
                source_row_number=rec.source_row_number,
            )
            if res_retro.status is ResolutionStatus.RESOLVED and res_retro.security_id is not None:
                cand = RawPriceStorageRow(
                    trading_date=rec.date,
                    security_id=res_retro.security_id,
                    universe_ticker=tkr,
                    historical_symbol=rec.historical_symbol,
                    historical_isin=rec.isin,
                    series=rec.series,
                    open=rec.open,
                    high=rec.high,
                    low=rec.low,
                    close=rec.close,
                    volume=rec.volume,
                    previous_close=rec.previous_close,
                    source_archive=rec.source_archive,
                    source_archive_sha256=rec.source_archive_sha256,
                    source_row_number=rec.source_row_number,
                    identity_policy="retrospective",
                    identity_status=res_retro.status.value,
                    quality_status="raw_valid",
                    corporate_action_coverage="unknown",
                    adjustment_eligibility=cr_retro.adjustment_eligibility.value,
                    research_readiness="not_ready",
                )
                key = (rec.date, tkr)
                if key in retro_p:
                    if _rows_equal_ohlcv_identity(retro_p[key], cand):
                        duplicates += 1
                    else:
                        conflicts += 1
                        errors.append(f"Conflicting retrospective observation for {key}: existing close={retro_p[key].close} != incoming close={cand.close}")
                else:
                    retro_p[key] = cand
                    added_retro += 1
            else:
                exclusions += 1

            # Strict PIT resolution (evaluated independently)
            res_pit = request.identity_registry.resolve(rec.date, "NSE", rec.historical_symbol, rec.isin, rec.series, as_of=rec.date)
            cr_pit = classify_cell_readiness(rec.date, sec_id, tkr, ok, res_pit.status.value, rec.series, 0)
            pit_r[(rec.date, tkr)] = ReadinessStorageRow(
                trading_date=rec.date,
                security_id=sec_id,
                universe_ticker=tkr,
                identity_policy="strict_pit",
                cell_state="resolved_raw_valid" if res_pit.status is ResolutionStatus.RESOLVED else "pit_unavailable",
                raw_valid=ok,
                identity_status=res_pit.status.value,
                corporate_action_coverage="unknown",
                adjustment_eligibility=cr_pit.adjustment_eligibility.value,
                research_readiness="not_ready",
                historical_symbol=rec.historical_symbol,
                historical_isin=rec.isin,
                source_archive=rec.source_archive,
                source_row_number=rec.source_row_number,
            )
            if res_pit.status is ResolutionStatus.RESOLVED and res_pit.security_id is not None:
                cand_pit = RawPriceStorageRow(
                    trading_date=rec.date,
                    security_id=res_pit.security_id,
                    universe_ticker=tkr,
                    historical_symbol=rec.historical_symbol,
                    historical_isin=rec.isin,
                    series=rec.series,
                    open=rec.open,
                    high=rec.high,
                    low=rec.low,
                    close=rec.close,
                    volume=rec.volume,
                    previous_close=rec.previous_close,
                    source_archive=rec.source_archive,
                    source_archive_sha256=rec.source_archive_sha256,
                    source_row_number=rec.source_row_number,
                    identity_policy="strict_pit",
                    identity_status=res_pit.status.value,
                    quality_status="raw_valid",
                    corporate_action_coverage="unknown",
                    adjustment_eligibility=cr_pit.adjustment_eligibility.value,
                    research_readiness="not_ready",
                )
                key = (rec.date, tkr)
                if key in pit_p:
                    if _rows_equal_ohlcv_identity(pit_p[key], cand_pit):
                        duplicates += 1
                    else:
                        conflicts += 1
                        errors.append(f"Conflicting strict_pit observation for {key}")
                else:
                    pit_p[key] = cand_pit
                    added_pit += 1

    if conflicts > 0:
        return UpdateResult(
            status=UpdateStatus.REJECTED_CONFLICT,
            parent_generation=parent_gen,
            resulting_generation=parent_gen,
            requested_dates=req_dates,
            duplicate_rows=duplicates,
            conflict_count=conflicts,
            identity_exclusions=exclusions,
            raw_archives_read=archives_read,
            errors=tuple(errors),
            blockers=tuple(blockers),
        )

    retro_p_list = list(retro_p.values())
    pit_p_list = list(pit_p.values())
    retro_r_list = list(retro_r.values())
    pit_r_list = list(pit_r.values())
    retro_findings = _recompute_findings("retrospective", retro_p_list, request.thresholds)
    pit_findings = _recompute_findings("strict_pit", pit_p_list, request.thresholds)
    all_findings = retro_findings + pit_findings
    digest = _compute_content_digest(retro_p_list, pit_p_list, retro_r_list, pit_r_list, all_findings)

    # Idempotent no-op when all delivered rows already existed identically
    if parent_gen is not None and added_retro == 0 and added_pit == 0 and request.allow_empty_noop:
        return UpdateResult(
            status=UpdateStatus.NO_OP_DUPLICATE,
            parent_generation=parent_gen,
            resulting_generation=parent_gen,
            requested_dates=req_dates,
            duplicate_rows=duplicates,
            identity_exclusions=exclusions,
            retro_findings_count=len(retro_findings),
            pit_findings_count=len(pit_findings),
            raw_archives_read=archives_read,
            blockers=tuple(blockers),
            content_digest=digest,
        )

    if request.dry_run:
        return UpdateResult(
            status=UpdateStatus.VALIDATED,
            parent_generation=parent_gen,
            resulting_generation=parent_gen,
            requested_dates=req_dates,
            added_retro_rows=added_retro,
            added_pit_rows=added_pit,
            duplicate_rows=duplicates,
            identity_exclusions=exclusions,
            retro_findings_count=len(retro_findings),
            pit_findings_count=len(pit_findings),
            raw_archives_read=archives_read,
            blockers=tuple(blockers),
            content_digest=digest,
        )

    target_gen = _deterministic_generation_id(parent_gen, request.deliveries, request.calendar_extension, request.identity_registry)
    meta = {
        "dataset_kind": "raw_unadjusted_only",
        "parent_generation": parent_gen,
        "calendar_extension_version": request.calendar_extension.version,
        "corporate_action_coverage": "unknown",
        "certified_adjusted_rows": 0,
        "research_readiness": "not_ready",
        "requested_dates": [d.isoformat() for d in req_dates],
        "input_deliveries": [
            {
                "date": d.trading_date.isoformat(),
                "filename": d.resolved_filename(),
                "format": d.source_format.value,
                "sha256": d.expected_sha256.lower(),
                "provenance": d.delivery_provenance,
                "authorization_ref": d.authorization_ref,
            }
            for d in sorted(request.deliveries, key=lambda x: (x.trading_date, x.resolved_filename()))
        ],
        "counts": {
            "added_retro_rows": added_retro,
            "added_pit_rows": added_pit,
            "duplicate_rows": duplicates,
            "identity_exclusions": exclusions,
            "retro_total_rows": len(retro_p_list),
            "pit_total_rows": len(pit_p_list),
            "retro_findings": len(retro_findings),
            "pit_findings": len(pit_findings),
        },
        "content_digest": digest,
    }
    writers = {
        "raw/prices_retrospective_raw.parquet": lambda p: write_raw_prices_parquet(retro_p_list, p),
        "raw/prices_retrospective_raw.csv": lambda p: export_contract1_csv(retro_p_list, p),
        "raw/prices_strict_pit_raw.parquet": lambda p: write_raw_prices_parquet(pit_p_list, p),
        "raw/prices_strict_pit_raw.csv": lambda p: export_contract1_csv(pit_p_list, p),
        "audit/readiness_retrospective.parquet": lambda p: write_readiness_parquet(retro_r_list, p),
        "audit/readiness_strict_pit.parquet": lambda p: write_readiness_parquet(pit_r_list, p),
        "audit/quality_findings.parquet": lambda p: write_quality_findings_parquet(all_findings, p),
    }
    pointer = publish_dataset_generation(
        dataset_dir,
        target_gen,
        writers,
        meta,
        expected_parent_generation=parent_gen,
    )
    return UpdateResult(
        status=UpdateStatus.APPLIED,
        parent_generation=parent_gen,
        resulting_generation=pointer["generation_id"],
        requested_dates=req_dates,
        added_retro_rows=added_retro,
        added_pit_rows=added_pit,
        duplicate_rows=duplicates,
        identity_exclusions=exclusions,
        retro_findings_count=len(retro_findings),
        pit_findings_count=len(pit_findings),
        raw_archives_read=archives_read,
        blockers=tuple(blockers),
        content_digest=digest,
    )


def recover_staging_directories(dataset_dir: Path) -> int:
    """Remove abandoned ``.staging-*`` directories left by hard crashes."""
    gens_dir = Path(dataset_dir) / "generations"
    if not gens_dir.is_dir():
        return 0
    removed = 0
    for child in gens_dir.iterdir():
        if child.is_dir() and child.name.startswith(".staging-"):
            shutil.rmtree(child, ignore_errors=True)
            removed += 1
    return removed


def _load_request_from_json(path: Path, dry_run: bool = False) -> UpdateRequest:
    cfg = json.loads(Path(path).read_text(encoding="utf-8"))
    base_dir = Path(path).resolve().parent

    def _res(p: str) -> Path:
        pp = Path(p)
        return pp if pp.is_absolute() else (base_dir / pp)

    id_cfg = json.loads(_res(cfg["identity_config"]).read_text(encoding="utf-8"))
    reg = IdentityRegistry.from_json_dict(id_cfg)
    base_cal = TradingCalendar.from_json(_res(cfg["base_calendar"])) if cfg.get("base_calendar") else None
    ext_entries = tuple(
        CalendarExtensionEntry(
            trading_date=date.fromisoformat(e["trading_date"]),
            session_type=ExtensionSessionType(e["session_type"]),
            evidence=e["evidence"],
            description=e.get("description", ""),
        )
        for e in cfg.get("calendar_extension", {}).get("entries", [])
    )
    cal_ext = CalendarExtension(
        version=cfg.get("calendar_extension", {}).get("version", "none"),
        entries=ext_entries,
    )
    deliveries = tuple(
        LocalDelivery(
            trading_date=date.fromisoformat(d["trading_date"]),
            archive_path=_res(d["archive_path"]),
            source_format=ArchiveFormat(d["source_format"]),
            expected_sha256=d["expected_sha256"],
            delivery_provenance=d["delivery_provenance"],
            authorization_ref=d["authorization_ref"],
            source_filename=d.get("source_filename"),
        )
        for d in cfg.get("deliveries", [])
    )
    return UpdateRequest(
        dataset_dir=_res(cfg["dataset_dir"]),
        deliveries=deliveries,
        identity_registry=reg,
        calendar_extension=cal_ext,
        base_calendar=base_cal,
        dry_run=dry_run,
    )


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Singularity incremental daily market data update CLI.")
    sub = parser.add_subparsers(dest="cmd", required=True)

    p_stat = sub.add_parser("status", help="Inspect active dataset generation")
    p_stat.add_argument("--dataset-dir", type=Path, required=True)

    p_ver = sub.add_parser("verify", help="Verify active generation checksums")
    p_ver.add_argument("--dataset-dir", type=Path, required=True)

    p_res = sub.add_parser("resume", help="Clean abandoned staging directories and verify active generation")
    p_res.add_argument("--dataset-dir", type=Path, required=True)

    for cmd_name, help_txt in (
        ("plan", "Create a read-only update plan from a request JSON"),
        ("validate", "Validate authorized local deliveries without publishing"),
        ("dry-run", "Run full validation and merge preview without publishing"),
        ("apply", "Validate, merge, and atomically publish an authorized update"),
    ):
        pc = sub.add_parser(cmd_name, help=help_txt)
        pc.add_argument("--request", type=Path, required=True)

    args = parser.parse_args(argv)
    try:
        if args.cmd == "status":
            m = verify_published_generation(args.dataset_dir)
            print(json.dumps({
                "generation_id": m["generation_id"],
                "dataset_kind": m.get("dataset_kind"),
                "corporate_action_coverage": m.get("corporate_action_coverage"),
                "research_readiness": m.get("research_readiness"),
                "counts": m.get("counts", {}),
                "artifacts": len(m.get("artifacts", {})),
            }, indent=2))
            return 0
        if args.cmd == "verify":
            m = verify_published_generation(args.dataset_dir)
            print(f"VERIFIED: {m['generation_id']} ({len(m['artifacts'])} artifacts)")
            return 0
        if args.cmd == "resume":
            cleaned = recover_staging_directories(args.dataset_dir)
            m = verify_published_generation(args.dataset_dir)
            print(json.dumps({"cleaned_staging_dirs": cleaned, "active_generation": m["generation_id"]}, indent=2))
            return 0
        if args.cmd == "plan":
            req = _load_request_from_json(args.request, dry_run=True)
            pl = plan_update(req)
            print(json.dumps({
                "parent_generation": pl.parent_generation,
                "target_generation": pl.target_generation,
                "requested_dates": [d.isoformat() for d in pl.requested_dates],
                "accepted_deliveries": list(pl.accepted_deliveries),
                "rejected_calendar_dates": [d.isoformat() for d in pl.rejected_calendar_dates],
                "calendar_extension_version": pl.calendar_extension_version,
                "corporate_action_coverage": pl.corporate_action_coverage,
                "research_readiness": pl.research_readiness,
            }, indent=2))
            return 0 if not pl.rejected_calendar_dates else 1
        if args.cmd in ("validate", "dry-run", "apply"):
            req = _load_request_from_json(args.request, dry_run=(args.cmd != "apply"))
            res = run_incremental_update(req)
            print(json.dumps({
                "status": res.status.value,
                "parent_generation": res.parent_generation,
                "resulting_generation": res.resulting_generation,
                "requested_dates": [d.isoformat() for d in res.requested_dates],
                "added_retro_rows": res.added_retro_rows,
                "added_pit_rows": res.added_pit_rows,
                "duplicate_rows": res.duplicate_rows,
                "conflict_count": res.conflict_count,
                "identity_exclusions": res.identity_exclusions,
                "retro_findings_count": res.retro_findings_count,
                "pit_findings_count": res.pit_findings_count,
                "raw_archives_read": res.raw_archives_read,
                "corporate_action_coverage": res.corporate_action_coverage,
                "research_readiness": res.research_readiness,
                "errors": list(res.errors),
                "blockers": list(res.blockers),
                "content_digest": res.content_digest,
            }, indent=2))
            return 0 if res.status in (UpdateStatus.VALIDATED, UpdateStatus.APPLIED, UpdateStatus.NO_OP_DUPLICATE) else 1
    except Exception as exc:
        print(f"ERROR: {exc}", file=sys.stderr)
        return 1
    return 2


if __name__ == "__main__":
    raise SystemExit(main())
