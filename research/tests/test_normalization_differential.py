"""Independent end-to-end differential, bounded exhaustive, determinism, and failure-injection tests."""

from datetime import date
from decimal import Decimal, localcontext
import hashlib
import io
import itertools
import json
import os
from pathlib import Path
import random
import subprocess
import sys
import zipfile

import pytest

from research.data_pipeline.bhavcopy import ArchiveFormat, LEGACY_REQUIRED_COLUMNS, UDIFF_REQUIRED_COLUMNS
from research.data_pipeline import normalization as nm
from research.tests.support.reference_normalizer import ref_normalize_archive_bytes


def _zip_csv(name: str, text: str, compression: int = zipfile.ZIP_DEFLATED) -> bytes:
    buf = io.BytesIO()
    with zipfile.ZipFile(buf, "w", compression=compression) as zf:
        zf.writestr(name, text.encode("utf-8"))
    return buf.getvalue()


def _legacy(rows: list[str]) -> bytes:
    hdr = ",".join(LEGACY_REQUIRED_COLUMNS) + ",PREVCLOSE,TOTTRDVAL,TOTALTRADES,\n"
    return _zip_csv("cm05JUL2024bhav.csv", hdr + "".join(rows))


def _udiff(rows: list[str]) -> bytes:
    hdr = ",".join(UDIFF_REQUIRED_COLUMNS) + ",PrvsClsgPric,FinInstrmId,FinInstrmTp,TtlTrfVal,TtlNbOfTxsExctd\n"
    return _zip_csv("BhavCopy.csv", hdr + "".join(rows))


def _assert_matches_ref(prod: nm.ArchiveNormalizationResult, ref) -> int:
    assert prod.ok == ref.ok
    assert (prod.source_rows, prod.accepted_rows, prod.rejected_rows, prod.excluded_rows) == (
        ref.source_rows, ref.accepted_rows, ref.rejected_rows, ref.excluded_rows
    )
    assert prod.issue_counts == ref.issue_counts
    assert len(prod.records) == len(ref.records)
    field_comps = 0
    for pr, rr in zip(prod.records, ref.records):
        assert (
            pr.date, pr.historical_symbol, pr.series, pr.isin,
            pr.open, pr.high, pr.low, pr.close, pr.volume, pr.previous_close,
            pr.source_format, pr.source_archive, pr.source_archive_sha256,
            pr.source_row_number, pr.instrument_id, pr.instrument_type,
            pr.traded_value, pr.total_trades,
        ) == (
            rr.date, rr.historical_symbol, rr.series, rr.isin,
            rr.open, rr.high, rr.low, rr.close, rr.volume, rr.previous_close,
            rr.source_format, rr.source_archive, rr.source_archive_sha256,
            rr.source_row_number, rr.instrument_id, rr.instrument_type,
            rr.traded_value, rr.total_trades,
        )
        field_comps += 18
    return field_comps


def test_differential_end_to_end_multi_archive():
    """Compare complete multi-row synthetic archives across both formats."""
    rng = random.Random(20261228)
    archives_done = 0
    source_rows_compared = 0
    field_comparisons = 0

    for idx in range(50):
        fmt = ArchiveFormat.LEGACY if idx % 2 == 0 else ArchiveFormat.UDIFF
        target = date(2024, 7, 5) if fmt is ArchiveFormat.LEGACY else date(2024, 7, 8)
        rows: list[str] = []
        n_rows = 40
        for r in range(n_rows):
            sym = f"SYM{r % 18:02d}"
            isin = f"INE{r % 18:03d}A01021"
            kind = rng.choice(["valid", "valid", "valid", "non_eq", "bad_num", "bad_ohlc", "zero_vol", "dup", "conflict", "bad_isin"])
            base = rng.randint(10, 5000)
            op, hi, lo, cl, vol, pv = str(base), str(base + 10), str(base - 5), str(base + 2), str(rng.randint(1, 5000)), str(base - 1)
            srs = "EQ"
            itp = "STK"
            if kind == "non_eq":
                srs = rng.choice(["BE", "BZ", "GS"])
            elif kind == "bad_num":
                op = rng.choice(["NaN", "-5", "1e2", '"1,000"', "abc"])
            elif kind == "bad_ohlc":
                hi = str(base - 10)
            elif kind == "zero_vol":
                vol = "0"
            elif kind == "bad_isin":
                isin = "BAD"
            elif kind == "dup" and r > 0:
                rows.append(rows[-1])
                continue
            elif kind == "conflict" and r > 0:
                sym = "SYM00"
                isin = "INE000A01021"
                cl = str(base + 99)
            if fmt is ArchiveFormat.LEGACY:
                rows.append(f"{sym},{srs},{op},{hi},{lo},{cl},{vol},05-JUL-2024,{isin},{pv},1000,10,\n")
            else:
                if r % 11 == 0 and kind == "non_eq":
                    itp = "BND"
                    srs = "EQ"
                rows.append(f"2024-07-08,{sym},{srs},{op},{hi},{lo},{cl},{vol},{isin},{pv},{r},{itp},1000,10\n")

        payload = _legacy(rows) if fmt is ArchiveFormat.LEGACY else _udiff(rows)
        prod = nm.normalize_archive_bytes(payload, target, fmt, f"syn_{idx}.zip")
        ref = ref_normalize_archive_bytes(payload, target, fmt.value, f"syn_{idx}.zip")
        field_comparisons += _assert_matches_ref(prod, ref)
        archives_done += 1
        source_rows_compared += prod.source_rows

    assert archives_done == 50
    assert source_rows_compared == 2000
    assert field_comparisons > 0


def test_exhaustive_bounded_ohlc_and_volume_domain():
    """Exhaustively enumerate finite OHLC + volume combinations across both formats."""
    prices = ("0", "10", "10.50", "20", "-1", "NaN")
    volumes = ("0", "100", "-1", "1.5")
    # 6^4 * 4 = 5,184 combinations per format, tested as rows in 2 batches (1 per format).
    # Note: invalid numeric strings trigger row_error; valid OHLC checked strictly.
    total_combos = 0
    for fmt in (ArchiveFormat.LEGACY, ArchiveFormat.UDIFF):
        target = date(2024, 7, 5) if fmt is ArchiveFormat.LEGACY else date(2024, 7, 8)
        rows = []
        for idx, (o, h, l, c, v) in enumerate(itertools.product(prices, prices, prices, prices, volumes)):
            sym = f"S{idx:05d}"
            isin = f"INE{idx % 100000:05d}A0101"
            if fmt is ArchiveFormat.LEGACY:
                rows.append(f"{sym},EQ,{o},{h},{l},{c},{v},05-JUL-2024,{isin},10,100,1,\n")
            else:
                rows.append(f"2024-07-08,{sym},EQ,{o},{h},{l},{c},{v},{isin},10,{idx},STK,100,1\n")
            total_combos += 1
        payload = _legacy(rows) if fmt is ArchiveFormat.LEGACY else _udiff(rows)
        prod = nm.normalize_archive_bytes(payload, target, fmt, f"exh_{fmt.value}.zip")
        ref = ref_normalize_archive_bytes(payload, target, fmt.value, f"exh_{fmt.value}.zip")
        _assert_matches_ref(prod, ref)
    assert total_combos == (len(prices) ** 4) * len(volumes) * 2


def test_determinism_decimal_context_and_row_order():
    rows = [
        "2024-07-08,ZETA,EQ,100.1234,105.5678,99.0001,102.3456,500,INE001A01021,100,1,STK,100,1\n",
        "2024-07-08,ALFA,EQ,50.00,55.00,49.00,52.00,100,INE002A01021,50,2,STK,100,1\n",
        "2024-07-08,CONF,EQ,10,12,9,11,100,INE003A01021,10,3,STK,100,1\n",
        "2024-07-08,CONF,EQ,10,12,9,12,100,INE003A01021,10,3,STK,100,1\n",
    ]
    with localcontext() as ctx:
        ctx.prec = 4  # Low global precision must NOT round exact Decimal values!
        r1 = nm.normalize_archive_bytes(_udiff(rows), date(2024, 7, 8), ArchiveFormat.UDIFF, "d.zip")
    with localcontext() as ctx:
        ctx.prec = 50
        r2 = nm.normalize_archive_bytes(_udiff(list(reversed(rows))), date(2024, 7, 8), ArchiveFormat.UDIFF, "d.zip")
    assert r1.ok and r2.ok
    assert [(r.historical_symbol, r.open, r.high, r.low, r.close) for r in r1.records] == [
        (r.historical_symbol, r.open, r.high, r.low, r.close) for r in r2.records
    ]
    assert r1.records[1].open == Decimal("100.1234")
    assert r1.issue_counts == r2.issue_counts == {"conflicting_duplicate": 2}


def test_determinism_hash_seeds_subprocess():
    code = (
        "from datetime import date; import io, zipfile; "
        "from research.data_pipeline.bhavcopy import ArchiveFormat, UDIFF_REQUIRED_COLUMNS; "
        "from research.data_pipeline.normalization import normalize_archive_bytes; "
        "hdr=','.join(UDIFF_REQUIRED_COLUMNS)+',PrvsClsgPric,FinInstrmId,FinInstrmTp,TtlTrfVal,TtlNbOfTxsExctd\\n'; "
        "txt=hdr+'2024-07-08,B,EQ,10,12,9,11,5,INE001A01021,10,1,STK,1,1\\n2024-07-08,A,EQ,20,22,19,21,5,INE002A01021,20,2,STK,1,1\\n'; "
        "b=io.BytesIO(); z=zipfile.ZipFile(b,'w'); z.writestr('x.csv',txt); z.close(); "
        "r=normalize_archive_bytes(b.getvalue(),date(2024,7,8),ArchiveFormat.UDIFF,'x.zip'); "
        "print([(x.historical_symbol,str(x.close)) for x in r.records])"
    )
    outs = []
    for seed in ("1", "42", "9999"):
        env = dict(os.environ, PYTHONHASHSEED=seed, PYTHONDONTWRITEBYTECODE="1")
        p = subprocess.run([sys.executable, "-B", "-c", code], capture_output=True, text=True, env=env, check=True)
        outs.append(p.stdout.strip())
    assert len(set(outs)) == 1


def test_cli_subprocess_entrypoint(tmp_path: Path):
    (tmp_path / "manifest.json").write_text('{"schema_version": 1, "records": {}}', encoding="utf-8")
    p = subprocess.run(
        [sys.executable, "-B", "-m", "research.data_pipeline.normalization", "--date", "2024-07-08", "--raw-dir", str(tmp_path)],
        capture_output=True,
        text=True,
    )
    assert p.returncode == 1
    data = json.loads(p.stdout)
    assert data["results"][0]["fatal_error"] == "No manifest entry for 2024-07-08"


def test_failure_injection_preserves_files_and_manifest(tmp_path: Path, monkeypatch):
    raw = tmp_path / "raw"
    raw.mkdir()
    zp = raw / "udiff/2024/07/x.zip"
    zp.parent.mkdir(parents=True)
    payload = _udiff(["2024-07-08,INFY,EQ,100,105,99,102,1000,INE009A01021,100,1,STK,1,1\n"])
    zp.write_bytes(payload)
    orig_sha = hashlib.sha256(payload).hexdigest()
    manifest_text = json.dumps({
        "schema_version": 1,
        "records": {
            "2024-07-08": {
                "requested_date": "2024-07-08",
                "calendar_classification": "regular_trading",
                "source_format": "udiff",
                "source_url": "https://nsearchives.nseindia.com/x.zip",
                "status": "downloaded",
                "http_status": 200,
                "attempts": 1,
                "archive_path": "udiff/2024/07/x.zip",
                "file_size": len(payload),
                "sha256": orig_sha,
                "validation_result": "ok",
                "retrieved_at_utc": "2026-12-26T00:00:00+00:00",
                "error_classification": None,
                "retry_eligible": False,
                "row_count": 1,
                "reconciliation_note": None,
            }
        },
    })
    mp = raw / "manifest.json"
    mp.write_text(manifest_text, encoding="utf-8")

    # Good run
    ok_res = nm.normalize_date_from_manifest(date(2024, 7, 8), raw_dir=raw)
    assert ok_res.ok and ok_res.accepted_rows == 1

    # Simulated PermissionError on read
    def boom(*a, **k):
        raise PermissionError("denied")

    monkeypatch.setattr(Path, "read_bytes", boom)
    with pytest.raises(PermissionError):
        nm.normalize_date_from_manifest(date(2024, 7, 8), raw_dir=raw)
    monkeypatch.undo()

    # Original archive and manifest remain byte-identical
    assert hashlib.sha256(zp.read_bytes()).hexdigest() == orig_sha
    assert mp.read_text(encoding="utf-8") == manifest_text
