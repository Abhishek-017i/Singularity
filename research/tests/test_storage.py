"""Unit, round-trip, publication-safety, corruption, and Hypothesis tests for storage.py."""

from datetime import date
from decimal import Decimal
import json
from pathlib import Path

from hypothesis import HealthCheck, given, settings, strategies as st
import pyarrow as pa
import pyarrow.parquet as pq
import pytest

from research.data_pipeline.storage import (
    QualityFindingStorageRow,
    RawPriceStorageRow,
    ReadinessStorageRow,
    publish_dataset_generation,
    read_quality_findings_parquet,
    read_raw_prices_parquet,
    read_readiness_parquet,
    verify_published_generation,
    write_dataset_manifest,
    write_quality_findings_parquet,
    write_raw_prices_parquet,
    write_readiness_parquet,
)


def _row(**kw) -> RawPriceStorageRow:
    base = dict(
        trading_date=date(2024, 7, 8),
        security_id="SEC_0001",
        universe_ticker="INFY",
        historical_symbol="INFY",
        historical_isin="INE009A01021",
        series="EQ",
        open=Decimal("1600.2500"),
        high=Decimal("1620.5000"),
        low=Decimal("1595.0000"),
        close=Decimal("1610.7500"),
        volume=8_453_266_674,
        previous_close=Decimal("1598.1000"),
        source_archive="udiff/2024/07/x.zip",
        source_archive_sha256="a" * 64,
        source_row_number=2,
        identity_policy="strict_pit",
        identity_status="resolved",
        quality_status="raw_valid",
        corporate_action_coverage="unknown",
        adjustment_eligibility="ineligible_unknown_coverage",
        research_readiness="not_ready",
    )
    base.update(kw)
    return RawPriceStorageRow(**base)


def test_parquet_exact_round_trip_and_null_prev_close(tmp_path: Path):
    rows = [
        _row(universe_ticker="ZOMATO", security_id="SEC_0002", historical_symbol="ZOMATO", previous_close=None),
        _row(universe_ticker="INFY", security_id="SEC_0001"),
    ]
    dest = tmp_path / "prices.parquet"
    sha, size = write_raw_prices_parquet(rows, dest)
    assert size > 0 and len(sha) == 64
    got = read_raw_prices_parquet(dest)
    assert [r.universe_ticker for r in got] == ["INFY", "ZOMATO"]
    assert got[0].volume == 8_453_266_674
    assert got[0].open == Decimal("1600.2500")
    assert got[1].previous_close is None


def test_storage_validation_rejects_bad_inputs(tmp_path: Path):
    with pytest.raises(ValueError, match="duplicate"):
        write_raw_prices_parquet([_row(), _row()], tmp_path / "dup.parquet")
    with pytest.raises(ValueError, match="quarantined"):
        write_raw_prices_parquet([_row(universe_ticker="VBL")], tmp_path / "q.parquet")
    with pytest.raises(ValueError, match="corporate_action_coverage"):
        write_raw_prices_parquet([_row(corporate_action_coverage="complete")], tmp_path / "ca.parquet")
    with pytest.raises(ValueError, match="research_readiness"):
        write_raw_prices_parquet([_row(research_readiness="ready")], tmp_path / "rr.parquet")
    with pytest.raises(ValueError, match="silently round"):
        write_raw_prices_parquet([_row(open=Decimal("10.12345"))], tmp_path / "rnd.parquet")
    with pytest.raises(ValueError, match="int in"):
        write_raw_prices_parquet([_row(volume=1 << 63)], tmp_path / "ovf.parquet")
    with pytest.raises(ValueError, match="int in"):
        write_raw_prices_parquet([_row(volume=-1)], tmp_path / "vneg.parquet")
    with pytest.raises(ValueError, match="non-negative"):
        write_raw_prices_parquet([_row(open=Decimal("-1"))], tmp_path / "neg.parquet")
    with pytest.raises(ValueError, match="missing required"):
        write_raw_prices_parquet([_row(open=None)], tmp_path / "none.parquet")
    with pytest.raises(ValueError, match="finite Decimal"):
        write_raw_prices_parquet([_row(open=Decimal("NaN"))], tmp_path / "nan.parquet")
    with pytest.raises(ValueError, match="overflows decimal128"):
        write_raw_prices_parquet([_row(open=Decimal("1e14"))], tmp_path / "big.parquet")
    with pytest.raises(ValueError, match="overflows decimal128"):
        write_raw_prices_parquet([_row(open=Decimal("1e40"))], tmp_path / "huge.parquet")
    with pytest.raises(ValueError, match="invalid trading_date"):
        write_raw_prices_parquet([_row(trading_date="2024-07-08")], tmp_path / "baddate.parquet")
    with pytest.raises(ValueError, match="invalid source_row_number"):
        write_raw_prices_parquet([_row(source_row_number=0)], tmp_path / "badrow.parquet")

    bad_pq = tmp_path / "bad.parquet"
    pq.write_table(pa.table({"x": [1, 2, 3]}), bad_pq)
    with pytest.raises(ValueError, match="unexpected Parquet schema"):
        read_raw_prices_parquet(bad_pq)

    corrupt_pq = tmp_path / "corrupt.parquet"
    corrupt_pq.write_bytes(b"NOT_A_PARQUET_FILE")
    with pytest.raises(pa.ArrowInvalid):
        read_raw_prices_parquet(corrupt_pq)

    emp = tmp_path / "empty.parquet"
    write_raw_prices_parquet([], emp)
    assert read_raw_prices_parquet(emp) == []

    mp = tmp_path / "manifest.json"
    h1 = write_dataset_manifest({"b": 2, "a": 1}, mp)
    h2 = write_dataset_manifest({"a": 1, "b": 2}, mp)
    assert h1 == h2


def test_readiness_and_findings_parquet_round_trip(tmp_path: Path):
    r_rows = [
        ReadinessStorageRow(
            trading_date=date(2024, 7, 8),
            security_id="SEC_0001",
            universe_ticker="INFY",
            identity_policy="strict_pit",
            cell_state="resolved_raw_valid",
            raw_valid=True,
            identity_status="resolved",
            corporate_action_coverage="unknown",
            adjustment_eligibility="ineligible_unknown_coverage",
            research_readiness="not_ready",
            historical_symbol="INFY",
            historical_isin="INE009A01021",
            source_archive="a.zip",
            source_row_number=2,
        ),
        ReadinessStorageRow(
            trading_date=date(2024, 7, 8),
            security_id="SEC_0020",
            universe_ticker="VBL",
            identity_policy="strict_pit",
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
        ),
    ]
    rp = tmp_path / "readiness.parquet"
    write_readiness_parquet(r_rows, rp)
    got_r = read_readiness_parquet(rp)
    assert len(got_r) == 2 and got_r[1].cell_state == "quarantined" and got_r[1].source_row_number is None

    with pytest.raises(ValueError, match="duplicate readiness"):
        write_readiness_parquet([r_rows[0], r_rows[0]], tmp_path / "rdup.parquet")
    with pytest.raises(ValueError, match="raw_valid must be bool"):
        write_readiness_parquet(
            [ReadinessStorageRow(**{**r_rows[0].__dict__, "raw_valid": 1})],
            tmp_path / "rbool.parquet",
        )
    bad_r = tmp_path / "bad_r.parquet"
    pq.write_table(pa.table({"x": [1]}), bad_r)
    with pytest.raises(ValueError, match="unexpected readiness Parquet schema"):
        read_readiness_parquet(bad_r)

    f_rows = [
        QualityFindingStorageRow(
            finding_id="f001",
            identity_policy="strict_pit",
            code="volume_spike",
            severity="info",
            disposition="review_anomaly",
            security_id="SEC_0001",
            universe_ticker="INFY",
            historical_symbol="INFY",
            historical_isin="INE009A01021",
            trading_date=date(2024, 7, 8),
            field="volume",
            observed_value="1000000",
            expected_constraint="< 10x median",
            provenance="a.zip#2",
            explanation="spike",
        )
    ]
    fp = tmp_path / "findings.parquet"
    write_quality_findings_parquet(f_rows, fp)
    got_f = read_quality_findings_parquet(fp)
    assert len(got_f) == 1 and got_f[0].finding_id == "f001"

    with pytest.raises(ValueError, match="duplicate finding_id"):
        write_quality_findings_parquet([f_rows[0], f_rows[0]], tmp_path / "fdup.parquet")
    bad_f = tmp_path / "bad_f.parquet"
    pq.write_table(pa.table({"x": [1]}), bad_f)
    with pytest.raises(ValueError, match="unexpected findings Parquet schema"):
        read_quality_findings_parquet(bad_f)


def test_atomic_generation_publication_and_failure_injection(tmp_path: Path):
    base = tmp_path / "ds"
    # Unrelated file preserved untouched
    unrelated = base / "keep_me.txt"
    base.mkdir(parents=True)
    unrelated.write_text("safe", encoding="utf-8")

    # Publish valid generation g1
    ptr1 = publish_dataset_generation(
        base,
        "g1",
        {"raw/prices.parquet": lambda p: write_raw_prices_parquet([_row()], p)},
        {"corporate_action_coverage": "unknown", "research_readiness": "not_ready"},
    )
    m1 = verify_published_generation(base)
    assert m1["generation_id"] == "g1"

    # Idempotent republication of identical g1 succeeds
    ptr1_dup = publish_dataset_generation(
        base,
        "g1",
        {"raw/prices.parquet": lambda p: write_raw_prices_parquet([_row()], p)},
        {"corporate_action_coverage": "unknown", "research_readiness": "not_ready"},
    )
    assert ptr1_dup == ptr1

    # Conflicting republication of immutable g1 rejected
    with pytest.raises(FileExistsError, match="immutable generation"):
        publish_dataset_generation(
            base,
            "g1",
            {"raw/prices.parquet": lambda p: write_raw_prices_parquet([_row(volume=42)], p)},
            {"corporate_action_coverage": "unknown", "research_readiness": "not_ready"},
        )

    # Interrupted generation g2 preserves active g1 and leaves no staging dirs
    def _boom(p: Path) -> None:
        p.write_bytes(b"partial")
        raise RuntimeError("simulated crash")

    with pytest.raises(RuntimeError, match="simulated crash"):
        publish_dataset_generation(base, "g2", {"raw/prices.parquet": _boom}, {"note": "fail"})
    assert verify_published_generation(base)["generation_id"] == "g1"
    assert not [d for d in (base / "generations").iterdir() if d.name.startswith(".staging-")]
    assert unrelated.read_text(encoding="utf-8") == "safe"

    # Concurrent publication lock blocks overlapping writer (OS-managed lock)
    from research.data_pipeline.storage import _publication_lock

    lock = base / ".publish.lock"
    with _publication_lock(lock):
        with pytest.raises(RuntimeError, match="concurrent publication lock"):
            publish_dataset_generation(
                base,
                "g3",
                {"raw/prices.parquet": lambda p: write_raw_prices_parquet([_row()], p)},
                {},
            )

    # Unsafe generation_id and artifact path rejected
    with pytest.raises(ValueError, match="unsafe generation_id"):
        publish_dataset_generation(base, "../escape", {}, {})
    with pytest.raises(ValueError, match="unsafe artifact path"):
        publish_dataset_generation(base, "g4", {"../escape.parquet": lambda p: None}, {})

    # Checksum mismatch detected
    art_path = base / "generations" / "g1" / "raw" / "prices.parquet"
    orig_bytes = art_path.read_bytes()
    art_path.write_bytes(orig_bytes + b"X")
    with pytest.raises(ValueError, match="byte-size mismatch"):
        verify_published_generation(base)
    art_path.write_bytes(orig_bytes[:-1] + bytes([orig_bytes[-1] ^ 0xFF]))
    with pytest.raises(ValueError, match="checksum mismatch"):
        verify_published_generation(base)
    art_path.write_bytes(orig_bytes)
    assert verify_published_generation(base)["generation_id"] == "g1"

    # Corrupt manifest JSON checksum detected
    man_path = base / "generations" / "g1" / "manifest.json"
    orig_man = man_path.read_bytes()
    man_path.write_text("{bad json", encoding="utf-8")
    with pytest.raises(ValueError, match="manifest checksum mismatch"):
        verify_published_generation(base)
    man_path.write_bytes(orig_man)

    # Corrupt current.json rejected
    cur_path = base / "current.json"
    orig_cur = cur_path.read_text(encoding="utf-8")
    cur_path.write_text("{bad", encoding="utf-8")
    with pytest.raises(ValueError, match="corrupt current.json"):
        verify_published_generation(base)
    cur_path.write_text(json.dumps({"generation_id": "g1"}), encoding="utf-8")
    with pytest.raises(ValueError, match="malformed current.json"):
        verify_published_generation(base)
    cur_path.write_text(orig_cur, encoding="utf-8")


_HYP = settings(max_examples=200, derandomize=True, deadline=None, suppress_health_check=[HealthCheck.too_slow])


@_HYP
@given(
    px=st.decimals(min_value=Decimal("0.01"), max_value=Decimal("500000"), places=2, allow_nan=False, allow_infinity=False),
    vol=st.integers(min_value=0, max_value=(1 << 62)),
)
def test_hyp_decimal_and_int64_storage_validation(tmp_path_factory, px: Decimal, vol: int):
    r = _row(open=px, high=px, low=px, close=px, volume=vol)
    d = tmp_path_factory.mktemp("pq") / "p.parquet"
    write_raw_prices_parquet([r], d)
    got = read_raw_prices_parquet(d)
    assert len(got) == 1 and got[0].open == px and got[0].volume == vol
